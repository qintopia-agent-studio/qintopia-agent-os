"""Durable alarm state for the single fireplace detector and its two recipients."""

import fcntl
import logging
import os
import sqlite3
import time
from contextlib import contextmanager
from itertools import groupby
from pathlib import Path


# The first dual-profile cutover starts an independent notification epoch.
# Keep the legacy receiver's state.db untouched for receiver-only rollback.
DATABASE = Path("/var/lib/qintopia-tuya-alerts/profile-alerts-v2.db")
SIGNALS = {"smoke_sensor_state": 1, "co_state": 2}
PROFILES = ("anan", "erhua")
RECEIPT_MS = 24_000
INTERVAL = 30_000
LATE = 60_000
RETRY_DELAYS = (5_000, 25_000, 30_000, 60_000)


def now_ms():
    return time.time_ns() // 1_000_000


def connect(path=DATABASE, *, create=False, readonly=False):
    mode = "ro" if readonly else ("rwc" if create else "rw")
    db = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode={mode}", uri=True,
                         isolation_level=None, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


@contextmanager
def transaction(db, *, write=True):
    db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def initialize(db, armed_at):
    with transaction(db):
        db.execute("""CREATE TABLE IF NOT EXISTS installation (
            id INTEGER PRIMARY KEY CHECK (id=1), armed_at INTEGER NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS signals (
            code TEXT PRIMARY KEY, value TEXT NOT NULL, reported_at INTEGER NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS incidents (
            id INTEGER PRIMARY KEY, active INTEGER NOT NULL, hazards INTEGER NOT NULL,
            reported_at INTEGER NOT NULL, closed_at INTEGER)""")
        if "closed_at" not in {col["name"] for col in db.execute("PRAGMA table_info(incidents)")}:
            db.execute("ALTER TABLE incidents ADD COLUMN closed_at INTEGER")
            db.execute("UPDATE incidents SET closed_at=reported_at WHERE active=0")
        if "verify_clear" not in {c["name"] for c in db.execute("PRAGMA table_info(incidents)")}:
            db.execute("ALTER TABLE incidents ADD COLUMN verify_clear INTEGER NOT NULL DEFAULT 0")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_unclosed ON incidents((1)) WHERE closed_at IS NULL")
        db.execute("""CREATE TABLE IF NOT EXISTS routes (
            incident INTEGER REFERENCES incidents(id), profile TEXT NOT NULL, due INTEGER,
            PRIMARY KEY(incident,profile))""")
        db.execute("""CREATE TABLE IF NOT EXISTS deliveries (
            incident INTEGER, profile TEXT, ordinal INTEGER, kind TEXT NOT NULL,
            hazards INTEGER NOT NULL, reported_at INTEGER NOT NULL, started_at INTEGER NOT NULL,
            status TEXT NOT NULL, receipt TEXT, attempt INTEGER NOT NULL DEFAULT 1, retry_at INTEGER,
            PRIMARY KEY(incident,profile,ordinal),
            FOREIGN KEY(incident,profile) REFERENCES routes(incident,profile))""")
        if "attempt" not in {col["name"] for col in db.execute("PRAGMA table_info(deliveries)")}:
            # Old failed/uncertain sends have no proof of a pre-launch failure. Never replay them.
            db.execute("ALTER TABLE deliveries ADD COLUMN attempt INTEGER NOT NULL DEFAULT 1")
            db.execute("ALTER TABLE deliveries ADD COLUMN retry_at INTEGER")
        db.execute("""CREATE INDEX IF NOT EXISTS notified ON deliveries(profile,incident DESC)
                      WHERE kind='alarm' AND status='accepted'""")
        db.execute("""CREATE INDEX IF NOT EXISTS in_flight ON deliveries(profile,started_at)
                      WHERE status='reserved'""")
        db.execute("""CREATE TABLE IF NOT EXISTS shadow_alarms (
                      code TEXT PRIMARY KEY, reported_at INTEGER NOT NULL)""")
        db.execute("INSERT OR IGNORE INTO installation(id,armed_at) VALUES(1,?)", (armed_at,))
        db.execute("""CREATE TABLE IF NOT EXISTS activations (code TEXT PRIMARY KEY,
            push_id INTEGER NOT NULL, received_at INTEGER NOT NULL, activated_at INTEGER NOT NULL)""")

        # NULL marks a historical route: preserve every receipt without adopting its slots.
        if "generation" not in {c["name"] for c in db.execute("PRAGMA table_info(routes)")}:
            db.execute("ALTER TABLE routes ADD COLUMN generation INTEGER")
        for column in ("launched_at", "completed_at", "intent_at", "claim_version", "covers_through"):
            if column not in {c["name"] for c in db.execute("PRAGMA table_info(deliveries)")}:
                db.execute(f"ALTER TABLE deliveries ADD COLUMN {column} INTEGER")
        db.execute("""CREATE TABLE IF NOT EXISTS mounts (profile TEXT PRIMARY KEY, generation INTEGER NOT NULL,
            mounted INTEGER NOT NULL, binding TEXT, since INTEGER NOT NULL, expires INTEGER NOT NULL)""")
        db.executemany("INSERT OR IGNORE INTO mounts VALUES(?,0,0,NULL,0,0)", [(p,) for p in PROFILES])
        db.execute("""CREATE TABLE IF NOT EXISTS drills (id INTEGER PRIMARY KEY, armed INTEGER NOT NULL,
            expires INTEGER NOT NULL, consumed INTEGER)""")
        db.execute("""CREATE TABLE IF NOT EXISTS self_checks (reported_at INTEGER PRIMARY KEY, received INTEGER NOT NULL)""")
        # No migration/backfill: only new qualified subscription transitions mint tickets.
        db.execute("""CREATE TABLE IF NOT EXISTS anan_once (
            token TEXT PRIMARY KEY, kind TEXT NOT NULL, generation INTEGER NOT NULL,
            push_id INTEGER NOT NULL, reported_at INTEGER NOT NULL, received_at INTEGER NOT NULL,
            hazards INTEGER NOT NULL, expires INTEGER NOT NULL, phase TEXT NOT NULL DEFAULT 'ready',
            create_at INTEGER, job_id TEXT, released_at INTEGER,
            UNIQUE(kind, generation, reported_at, hazards))""")
        db.execute("CREATE INDEX IF NOT EXISTS anan_once_ready ON anan_once(phase, received_at)")
        db.execute("""CREATE TABLE IF NOT EXISTS drill_routes (drill INTEGER REFERENCES drills, profile TEXT,
            generation INTEGER NOT NULL, status TEXT NOT NULL, receipt TEXT, launched_at INTEGER, completed_at INTEGER,
            PRIMARY KEY(drill,profile))""")
        if "cancelled_at" not in {c["name"] for c in db.execute("PRAGMA table_info(drills)")}:
            db.execute("ALTER TABLE drills ADD COLUMN cancelled_at INTEGER")
        for column in ("intent_at", "claim_version", "attempt"):
            if column not in {c["name"] for c in db.execute("PRAGMA table_info(drill_routes)")}:
                db.execute(f"ALTER TABLE drill_routes ADD COLUMN {column} INTEGER")

        # Local callback sequence, not an external message/device identifier. Only
        # known evidence is retained; never synthesize times for historical sends.
        for table, columns in (("installation", ("push_seq",)), ("incidents", ("push_id", "received_at")),
                               ("drills", ("push_id", "received_at")),
                               ("deliveries", ("push_id", "received_at", "delivery_generation"))):
            existing = {c["name"] for c in db.execute(f"PRAGMA table_info({table})")}
            for column in columns:
                if column not in existing:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {column} INTEGER")
                    if column == "delivery_generation":
                        db.execute("""UPDATE deliveries SET delivery_generation=(SELECT generation FROM routes r
                            WHERE r.incident=deliveries.incident AND r.profile=deliveries.profile)""")


@contextmanager
def profile_fence(db, profile, *, worker=False):
    if profile not in PROFILES:
        raise ValueError("not a fireplace profile")
    database = db.execute("PRAGMA database_list").fetchone()[2]
    suffix = "worker.lock" if worker else "lock"
    # flock needs only read access on local Linux filesystems. Inherit the
    # dedicated service group from the setgid directory, never require append.
    fd = os.open(f"{database}.{profile}.{suffix}", os.O_CREAT | os.O_RDONLY | os.O_NOFOLLOW, 0o640)
    with os.fdopen(fd, "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | (fcntl.LOCK_NB if worker else 0))
        yield


def reclaim(db, profile, now):
    # Called only under exclusive worker ownership. Historical NULL versions
    # cannot prove that the previous sender persisted intent before calling.
    unstarted = "profile=? AND claim_version=1 AND status='reserved' AND intent_at IS NULL AND launched_at IS NULL"
    with transaction(db):
        db.execute(f"UPDATE deliveries SET status='suppressed',completed_at=?,receipt='unstarted on restart' WHERE {unstarted}", (now, profile))
        db.execute(f"UPDATE drill_routes SET status='ready' WHERE {unstarted}", (profile,))


def change_mount(db, profile, action, clock, binding=None, expires=0):
    if profile not in PROFILES:
        raise ValueError("not a fireplace profile")
    with transaction(db):
        now = clock() if callable(clock) else clock
        row = db.execute("SELECT * FROM mounts WHERE profile=?", (profile,)).fetchone()
        mounted = row["mounted"]
        if action == "grant":
            if not mounted or not binding or expires <= now:
                raise ValueError("a current verified binding and mount are required")
            if binding == row["binding"] and row["expires"] == expires:
                return
        elif action in ("mount", "unmount", "revoke"):
            if action == "mount" and mounted:
                return
            mounted = (action == "mount") or (action == "revoke" and mounted)
            binding, expires = None, 0
        else:
            raise ValueError("unknown mount action")
        suppress_unstarted(db, profile, row["generation"], now)
        db.execute("""UPDATE mounts SET mounted=?,binding=?,expires=?,since=?,generation=generation+1
                      WHERE profile=?""", (mounted, binding, expires, now, profile))


def suppress_unstarted(db, profile, generation, now):
    db.execute("""UPDATE deliveries SET status='suppressed',completed_at=?,receipt='authorization changed'
        WHERE profile=? AND status='reserved' AND launched_at IS NULL AND intent_at IS NULL
          AND claim_version=1 AND incident IN (SELECT incident FROM routes WHERE profile=? AND generation=?)""",
               (now, profile, profile, generation))
    db.execute("""UPDATE drill_routes SET status='suppressed',completed_at=? WHERE profile=? AND generation=?
                  AND (status='ready' OR (status='reserved' AND claim_version=1)) AND launched_at IS NULL AND intent_at IS NULL""",
               (now, profile, generation))


def arm_drill(db, clock, seconds):
    if not 1 <= seconds <= 900:
        raise ValueError("drill must last 1..900 seconds")
    with transaction(db):
        now = clock()
        if danger(db):
            raise ValueError("cannot arm drill during unresolved danger")
        if db.execute("SELECT 1 FROM drills WHERE expires>? AND consumed IS NULL AND cancelled_at IS NULL", (now,)).fetchone():
            raise ValueError("one drill is already armed")
        db.execute("INSERT INTO drills(armed,expires) VALUES(?,?)", (now, now + seconds * 1000))


def danger(db):
    return db.execute("""SELECT 1 FROM incidents WHERE closed_at IS NULL
                         UNION ALL SELECT 1 FROM shadow_alarms LIMIT 1""").fetchone() is not None


ELIGIBLE = "mounted=1 AND binding IS NOT NULL AND since<=? AND expires>?"


def valid_time(point):
    # Device UTC milliseconds; leave room for the Beijing offset when formatting.
    at = point.get("time")
    return type(at) is int and 0 <= at < 253402214400000


def _valid_points(points):
    return [p for p in points if p.get("code") in SIGNALS and p.get("value") in ("alarm", "normal")
            and valid_time(p)]


def _record(db, points, received, *, from_shadow, push_id=None):
    # A cloud read is one snapshot, not a subscription packet of transitions.
    # In particular a later shadow alarm vetoes an earlier normal in the same read.
    if from_shadow:
        return _record_instant(db, points, received, from_shadow=True)
    fresh = False
    for _, group in groupby(sorted(points, key=lambda p: p['time']), key=lambda p: p['time']):
        fresh |= bool(_record_instant(db, group, received, from_shadow=False, push_id=push_id))
    return fresh


def _record_instant(db, points, received, *, from_shadow, push_id=None):
    cutoff = db.execute("SELECT armed_at FROM installation WHERE id=1").fetchone()[0]
    resolved_at = 0
    changed = False
    new_alarm = {}
    # Chronological order compares transient alarms against the pre-packet watermark,
    # even when a later normal in this packet supersedes them before commit.
    # Within one device instant normal/alarm conflicts resolve directly to alarm,
    # not to a fabricated clear-and-reactivate transition.
    ordered = {(p['time'], p['code']): p for p in sorted(points, key=lambda p: (p['time'], p['value'] == 'alarm'))}
    for point in ordered.values():
        code, value, at = point["code"], point["value"], point["time"]
        if at > received:
            logging.warning("future sensor timestamp ignored source=%s code=%s received=%d reported=%d",
                            "shadow" if from_shadow else "push", code, received, at)
            continue
        if at < cutoff:
            continue
        if from_shadow and value == "alarm":
            # A shadow alarm can veto an all-clear, but only a push can open or escalate an incident.
            db.execute("""
                INSERT INTO shadow_alarms SELECT ?,? WHERE NOT EXISTS (
                    SELECT 1 FROM signals WHERE code=? AND
                      (reported_at>? OR (reported_at=? AND value='alarm')))
                ON CONFLICT(code) DO UPDATE SET reported_at=MAX(reported_at,excluded.reported_at)
            """, (code, at, code, at, at))
            continue
        if not from_shadow:
            cleared = db.execute("""DELETE FROM shadow_alarms WHERE code=? AND
                (reported_at<? OR (reported_at=? AND ?='alarm'))""", (code, at, at, value))
            if cleared.rowcount:
                resolved_at = max(resolved_at, at)
        previous = db.execute("SELECT value FROM signals WHERE code=?", (code,)).fetchone()
        change = db.execute("""
            INSERT INTO signals VALUES(?,?,?) ON CONFLICT(code) DO UPDATE
            SET value=excluded.value, reported_at=excluded.reported_at
            WHERE excluded.reported_at > signals.reported_at OR
              (excluded.reported_at=signals.reported_at AND excluded.value='alarm' AND signals.value='normal')
        """, (code, value, at))
        changed |= bool(change.rowcount)
        if change.rowcount and value == "alarm" and (previous is None or previous[0] != "alarm"):
            new_alarm[code] = at
            db.execute("INSERT OR REPLACE INTO activations VALUES(?,?,?,?)", (code, push_id, received, at))
    if not changed and not resolved_at:
        return
    signals = db.execute("SELECT * FROM signals").fetchall()
    active = sum(SIGNALS[p["code"]] for p in signals if p["value"] == "alarm")
    incident = db.execute("SELECT * FROM incidents WHERE closed_at IS NULL").fetchone()
    if incident is None:
        if resolved_at and not active:
            db.execute("""UPDATE incidents SET closed_at=MAX(closed_at,?), push_id=?, received_at=?
                          WHERE id=(SELECT MAX(id) FROM incidents)""", (resolved_at, push_id, received))
        if not active or from_shadow:
            return bool(new_alarm)
    hazards = active | (incident["hazards"] if incident else 0)
    reported = max(p["reported_at"] for p in signals if SIGNALS[p["code"]] & (active or hazards))
    if incident is None:
        number = db.execute("INSERT INTO incidents(active,hazards,reported_at) VALUES(?,?,?)",
                            (active, hazards, reported)).lastrowid
    else:
        number = incident["id"]
    # Only a newly-applied hazardous device report can qualify an audience. An
    # already active signal is included in the message, not used as the trigger.
    triggers = [p["reported_at"] for p in signals if p["value"] == "alarm"
                and new_alarm.get(p["code"]) == p["reported_at"]]
    if not from_shadow and triggers:
        mint_anan(db, 'alarm', push_id, max(triggers), received, sum(SIGNALS[c] for c in new_alarm))
        db.execute(f"""INSERT INTO routes(incident,profile,due,generation)
                       SELECT ?,profile,?,generation FROM mounts WHERE profile='erhua' AND {ELIGIBLE}
                       ON CONFLICT(incident,profile) DO UPDATE SET due=excluded.due,generation=excluded.generation
                       WHERE routes.generation IS NOT NULL AND routes.generation<>excluded.generation""",
                   (number, received, min(max(triggers), received), received))
    if incident is None:
        return bool(new_alarm)
    closed = None
    if not active and db.execute("SELECT 1 FROM shadow_alarms LIMIT 1").fetchone() is None:
        closed = max(reported, resolved_at)
    db.execute("UPDATE incidents SET active=?,hazards=?,reported_at=?,closed_at=? WHERE id=?",
               (active, hazards, reported, closed, incident["id"]))
    if closed is not None:
        db.execute("UPDATE incidents SET push_id=?,received_at=? WHERE id=?",
                   (push_id, received if push_id is not None else None, number))
    if from_shadow and closed is not None:
        db.execute("UPDATE incidents SET verify_clear=1 WHERE id=?", (number,))
    return bool(new_alarm)


def mint_anan(db, kind, push_id, at, received, hazards):
    # Callback transaction + device watermarks are the only source of tickets.
    # No worker may rediscover work from incident history, a shadow read, or cron.
    db.execute(f"""INSERT OR IGNORE INTO anan_once
        (token,kind,generation,push_id,reported_at,received_at,hazards,expires)
        SELECT lower(hex(randomblob(16))),?,generation,?,?,?,?,expires
        FROM mounts WHERE profile='anan' AND {ELIGIBLE}""",
               (kind, push_id, at, received, hazards, at, received))


def cancel_drills(db, now):
    db.execute("UPDATE anan_once SET phase='suppressed' WHERE kind='drill' AND released_at IS NULL AND phase IN ('ready','creating','created','unknown')")
    db.execute("UPDATE drills SET cancelled_at=? WHERE cancelled_at IS NULL AND consumed IS NULL AND expires>?", (now, now))
    db.execute("""UPDATE drill_routes SET status='suppressed',completed_at=? WHERE
               (status='ready' OR (status='reserved' AND claim_version=1)) AND launched_at IS NULL AND intent_at IS NULL""", (now,))


def apply(db, points, received):
    valid = _valid_points(points)
    checks = sorted({p["time"] for p in points if p.get("code") == "checking_result"
                     and p.get("value") == "check_success" and valid_time(p)})
    if not valid and not checks:
        return
    with transaction(db):
        push_id = db.execute("UPDATE installation SET push_seq=COALESCE(push_seq,0)+1 WHERE id=1 RETURNING push_seq").fetchone()[0]
        fresh_danger = _record(db, valid, received, from_shadow=False, push_id=push_id) if valid else False
        unsafe = danger(db) or fresh_danger
        if unsafe:
            cancel_drills(db, received)
        for at in checks:
            if at > received:
                logging.warning("future self-check timestamp ignored received=%d reported=%d", received, at)
                continue
            new = db.execute("INSERT OR IGNORE INTO self_checks VALUES(?,?)", (at, received)).rowcount
            if not new or unsafe:
                continue
            drill = db.execute("""SELECT id,expires FROM drills WHERE consumed IS NULL AND cancelled_at IS NULL AND armed<? AND expires>?
                                  AND armed<=?""", (at, received, received)).fetchone()
            if drill:
                db.execute("UPDATE drills SET consumed=?,push_id=?,received_at=? WHERE id=?", (at, push_id, received, drill[0]))
                mint_anan(db, 'drill', push_id, at, received, 0)
                db.execute(f"""INSERT INTO drill_routes(drill,profile,generation,status)
                               SELECT ?,profile,generation,'ready' FROM mounts WHERE profile='erhua' AND {ELIGIBLE}""",
                           (drill[0], at, received))


def active_reports(db):
    return {r['code']: r['reported_at'] for r in db.execute("SELECT * FROM signals WHERE value='alarm'")}


def _alarm_job(db, incident, profile, now):
    key = (incident["id"], profile)
    past = db.execute("""SELECT * FROM deliveries WHERE incident=? AND profile=? AND kind='alarm'
                         ORDER BY ordinal""", key).fetchall()
    ordinal = past[-1]["ordinal"] + 1 if past else 1
    attempt = 1
    if past and (past[-1]["status"] == "suppressed" or (past[-1]["status"] == "failed" and past[-1]["retry_at"] is not None)):
        failed = past.pop()
        ordinal = failed["ordinal"]
        if failed["retry_at"] is not None and now < failed["retry_at"]:
            # Backoff belongs to the failed hazard set, not a newly raised danger.
            if not (incident['active'] & ~failed['hazards']):
                return None
        attempt = failed["attempt"] + 1
    if ordinal > 3:
        return None
    active = incident["active"]
    # Earlier deadlines for new hazards are derived at claim time. A withdrawn escalation
    # cannot overwrite the ordinary 30/60-second schedule for this group.
    due = incident["initial_due"] if incident["initial_due"] is not None else incident["reported_at"]
    reports = active_reports(db)
    activations = {r['code']: r for r in db.execute("SELECT * FROM activations") if r['code'] in reports}
    prior = past[-1] if past else None
    added = {code for code in reports if not prior or not prior['hazards'] & SIGNALS[code]
             or (code in activations and activations[code]['push_id'] > (prior['push_id'] or 0))}
    gained = bool(added)
    trigger = max(activations.values(), key=lambda r: r['push_id'], default=None)
    if past:
        def channel_time(row):
            for column in ("launched_at", "intent_at", "started_at"):
                if row[column] is not None:
                    return row[column]
        due = max(channel_time(past[0]) + len(past) * INTERVAL, channel_time(past[-1]) + INTERVAL)
        if not gained and now < due:
            return None
    if gained:
        due = max(reports[code] for code in added)
    late = now - due > LATE
    return dict(incident=key[0], latest_incident=key[0], profile=profile, ordinal=ordinal,
                kind="alarm", hazards=active, reports=reports, reported_at=incident["reported_at"],
                started_at=now, attempt=attempt, late=late, due_at=due,
                push_id=trigger['push_id'] if trigger else None, received_at=trigger['received_at'] if trigger else None)


def awaiting_warning(db, profile, generation, now):
    return db.execute("""SELECT 1 FROM deliveries JOIN routes USING(incident,profile)
        WHERE profile=? AND delivery_generation=? AND kind='alarm' AND status='unknown'
          AND completed_at IS NULL AND COALESCE(launched_at,intent_at)>? LIMIT 1""",
                      (profile, generation, now - RECEIPT_MS)).fetchone() is not None


def _recovery_job(db, profile, now, generation):
    # A group's last accepted warning is its outstanding obligation. A new incident
    # supersedes it only once that group has actually received a newer warning.
    last = db.execute("""SELECT incident FROM deliveries JOIN routes USING(incident,profile)
                         WHERE profile=? AND delivery_generation=? AND kind='alarm'
                         AND status='accepted' ORDER BY incident DESC LIMIT 1""", (profile, generation)).fetchone()
    if last is None:
        return None
    number = last["incident"]
    if awaiting_warning(db, profile, generation, now):
        return None
    covered = db.execute("""SELECT 1 FROM deliveries JOIN routes USING(incident,profile)
        WHERE profile=? AND delivery_generation=? AND kind='recovery' AND covers_through>=?
        AND intent_at IS NOT NULL AND status IN ('unknown','accepted') LIMIT 1""", (profile, generation, number)).fetchone()
    if covered:
        return None
    previous = db.execute("""SELECT status,attempt,retry_at FROM deliveries
                             WHERE incident=? AND profile=? AND ordinal=4""", (number, profile)).fetchone()
    attempt = 1
    if previous:
        retry = previous["status"] == "failed" and previous["retry_at"] is not None and now >= previous["retry_at"]
        if previous["status"] != "suppressed" and not retry:
            return None
        attempt = previous["attempt"] + 1
    # A brief subsequent incident may have cleared before its first notice reached this group.
    closed = db.execute("""SELECT MAX(id) AS latest, MAX(hazards & 1) | MAX(hazards & 2) AS hazards,
                                  MAX(closed_at) AS reported_at, MAX(verify_clear) AS verify_clear FROM incidents WHERE id>=?""",
                        (number,)).fetchone()
    source = db.execute("SELECT push_id,received_at FROM incidents WHERE id=?", (closed["latest"],)).fetchone()
    return dict(**dict(source), incident=number, latest_incident=closed["latest"], profile=profile, ordinal=4, kind="recovery",
                hazards=closed["hazards"], reported_at=closed["reported_at"], started_at=now,
                attempt=attempt, late=bool(closed["verify_clear"]) or now - closed["reported_at"] > LATE)


def _pending(db, profile, now):
    # The Hermes call times out in 24 s. A crashed sender still consumes its reserved
    # slot; waiting one interval lets subsequent slots progress without overlapping a live send.
    mount = db.execute(f"SELECT generation FROM mounts WHERE profile=? AND {ELIGIBLE}",
                       (profile, now, now)).fetchone()
    if not mount:
        return None
    generation = mount[0]
    opened = db.execute("""SELECT i.*,r.due AS initial_due FROM incidents AS i JOIN routes AS r ON r.incident=i.id
                           WHERE i.closed_at IS NULL AND r.profile=? AND r.generation=?""", (profile, generation)).fetchone()
    if opened:
        busy = db.execute("""SELECT 1 FROM deliveries WHERE incident=? AND profile=? AND kind='alarm'
                             AND status='reserved' AND started_at>? LIMIT 1""",
                          (opened["id"], profile, now - INTERVAL)).fetchone()
        if busy:
            return None
        return _alarm_job(db, opened, profile, now) if opened["active"] else None
    if danger(db):
        return None
    recovery = _recovery_job(db, profile, now, generation)
    if recovery:
        return recovery
    drill = db.execute("""SELECT d.id,d.consumed,d.expires,d.push_id,d.received_at,COALESCE(r.attempt,0)+1 AS attempt FROM drill_routes r JOIN drills d ON d.id=r.drill
                          WHERE profile=? AND generation=? AND status='ready' AND expires>? ORDER BY d.id LIMIT 1""",
                       (profile, generation, now)).fetchone()
    if drill:
        return dict(incident=drill[0], profile=profile, kind="drill", hazards=0, ordinal=1,
                    expires=drill["expires"], push_id=drill["push_id"], received_at=drill["received_at"], attempt=drill["attempt"], started_at=now, reported_at=drill[1], late=False)


def plan(db, profile, now=None):
    with transaction(db, write=False):
        candidate = _pending(db, profile, now_ms() if now is None else now)
        if candidate:
            candidate["generation"] = db.execute("SELECT generation FROM mounts WHERE profile=?", (profile,)).fetchone()[0]
        return candidate


def same_plan(a, b):
    return b is not None and all(a.get(k) == b.get(k) for k in
        ("generation", "incident", "latest_incident", "kind", "ordinal", "attempt", "hazards", "reported_at", "push_id"))


def verified_normal(db, points, now):
    effective = {r["code"]: r for r in db.execute("SELECT * FROM signals")}
    newest = {}
    for p in points:
        if p['time'] <= now:
            key = (p['time'], p['value'] == 'alarm')
            newest[p['code']] = max(key, newest.get(p['code'], (-1, False)))
    for code in SIGNALS:
        if code not in newest:
            return False
        at, alarm = newest[code]
        latest = effective.get(code)
        if latest is not None and latest['value'] != 'normal':
            return False
        if alarm and (latest is None or latest['reported_at'] <= at):
            return False
    return True


def reserve(db, profile, candidate, now=None, snapshot=None, admit=lambda kind: True, *, checked_at=None):
    with transaction(db):
        if now is None:
            now = now_ms()
        job = _pending(db, profile, now)
        generation = db.execute("SELECT generation FROM mounts WHERE profile=?", (profile,)).fetchone()[0]
        if not job or not same_plan(candidate, dict(job, generation=generation)):
            return None
        if job["late"] and not candidate["late"]:
            return None
        checked_at = now if checked_at is None else checked_at
        if not 0 <= now - checked_at <= LATE:
            return None
        points = _valid_points(snapshot or [])
        if points:
            _record(db, points, checked_at, from_shadow=True)
            if danger(db):
                cancel_drills(db, now)
            job = _pending(db, profile, now)
            if not job:
                return None
        if job["kind"] == "alarm" and job["late"]:
            if snapshot is None:
                return None
            # Even an empty *attempted* read does not prove normal. Under the
            # three-slot cap a stale subscribed danger can still warrant evacuation.
            job["checked_at"] = checked_at
        if job["kind"] == "recovery" and job["late"]:
            if not 0 <= now - checked_at <= LATE or not verified_normal(db, points, checked_at):
                return None
            job["verified_at"] = checked_at
            db.execute("UPDATE incidents SET verify_clear=0 WHERE id BETWEEN ? AND ?", (job["incident"], job["latest_incident"]))
        if not admit(job["kind"]):
            return None
        job["generation"] = generation
        if job["kind"] == "drill":
            db.execute("UPDATE drill_routes SET status='reserved',claim_version=1,attempt=? WHERE drill=? AND profile=?", (job["attempt"],job["incident"], profile))
            return job
        reserved = db.execute("""
            INSERT INTO deliveries(incident,profile,ordinal,kind,hazards,reported_at,started_at,status,attempt,claim_version,covers_through,delivery_generation,push_id,received_at)
            VALUES(:incident,:profile,:ordinal,:kind,:hazards,:reported_at,:started_at,'reserved',:attempt,1,:latest_incident,:generation,:push_id,:received_at)
            ON CONFLICT(incident,profile,ordinal) DO UPDATE SET hazards=excluded.hazards,
              reported_at=excluded.reported_at, started_at=excluded.started_at, status='reserved',
              claim_version=1,covers_through=excluded.covers_through,delivery_generation=excluded.delivery_generation,
               push_id=excluded.push_id, received_at=excluded.received_at,receipt=NULL, attempt=excluded.attempt, retry_at=NULL, launched_at=NULL, completed_at=NULL, intent_at=NULL
            WHERE deliveries.status IN ('failed','suppressed') AND excluded.attempt=deliveries.attempt+1
        """, job)
        return job if reserved.rowcount else None


def claim(db, profile, now=None, verify_late=None):
    candidate = plan(db, profile, now)
    if candidate:
        snapshot = verify_late() if candidate["late"] and verify_late else None
        return reserve(db, profile, candidate, now, snapshot)


def launchable(db, job, now):
    # Called under BEGIN IMMEDIATE, the same fence used by event ingestion and control.
    if job["kind"] == "drill":
        return not danger(db) and db.execute("""SELECT 1 FROM drill_routes r JOIN drills d ON r.drill=d.id
            WHERE drill=:incident AND profile=:profile AND generation=:generation AND r.attempt=:attempt AND status='reserved'
            AND launched_at IS NULL AND intent_at IS NULL AND expires>:now""", dict(job, now=now)).fetchone() is not None
    row = db.execute("""SELECT i.active,i.closed_at,i.reported_at FROM deliveries d JOIN routes r USING(incident,profile)
        JOIN incidents i ON i.id=d.incident WHERE d.incident=:incident AND d.profile=:profile
        AND r.generation=:generation AND d.ordinal=:ordinal AND d.attempt=:attempt AND d.kind=:kind
        AND d.hazards=:hazards AND d.reported_at=:reported_at AND d.started_at=:started_at
        AND d.status='reserved' AND d.launched_at IS NULL AND d.intent_at IS NULL""", job).fetchone()
    if not row:
        return False
    if job["kind"] == "alarm":
        newer = db.execute("""SELECT 1 FROM deliveries WHERE incident=:incident AND profile=:profile
                              AND ordinal>:ordinal AND kind='alarm' LIMIT 1""", job).fetchone()
        if newer or row["closed_at"] is not None or row["active"] != job["hazards"]:
            return False
        if now - job.get("checked_at", job["due_at"]) > LATE:
            return False
        job["reports"] = active_reports(db)
        trigger = db.execute("""SELECT a.push_id,a.received_at FROM activations a JOIN signals s USING(code)
            WHERE s.value='alarm' ORDER BY a.push_id DESC LIMIT 1""").fetchone()
        if trigger and trigger['push_id'] != job['push_id']:
            # Same mask but a different activation during binding resolution.
            # Re-plan its due time, eligibility and provenance before any call.
            return False
        if row["reported_at"] != job["reported_at"]:
            job["reported_at"] = row["reported_at"]
            db.execute("""UPDATE deliveries SET reported_at=:reported_at
                          WHERE incident=:incident AND profile=:profile AND ordinal=:ordinal""", job)
        return True
    latest = db.execute("""SELECT MAX(id),MAX(closed_at) FROM incidents WHERE id>=:incident""", job).fetchone()
    notified = db.execute("""SELECT MAX(incident) FROM deliveries JOIN routes USING(incident,profile)
        WHERE profile=:profile AND delivery_generation=:generation AND kind='alarm' AND status='accepted'""", job).fetchone()[0]
    evidence_at = job.get("verified_at", job["reported_at"])
    return (now - evidence_at <= LATE and not danger(db) and tuple(latest) == (job["latest_incident"], job["reported_at"])
            and notified == job["incident"] and not awaiting_warning(db, job["profile"], job["generation"], now))


def initiation(db, job, now, *, intent):
    table, key = (("drill_routes", "drill=:incident AND profile=:profile AND attempt=:attempt") if job["kind"] == "drill" else
                  ("deliveries", "incident=:incident AND profile=:profile AND ordinal=:ordinal AND attempt=:attempt"))
    # Unknown BEFORE crossing the process boundary: death anywhere from here
    # until receipt collection cannot leave a replayable slot.
    assignment = "intent_at=:now,status='unknown'" if intent else "launched_at=:now"
    db.execute(f"UPDATE {table} SET {assignment} WHERE {key}", dict(job, now=now))


def finish(db, job, status, receipt, completed_at=None):
    when = now_ms() if completed_at is None else completed_at
    # Only a committed channel attempt can produce a receipt.
    source = "unknown" if job.get("intent") or status in ("accepted", "unknown") else "reserved"
    if job["kind"] == "drill":
        return db.execute("""UPDATE drill_routes SET status=?,receipt=?,completed_at=?
                      WHERE drill=? AND profile=? AND attempt=? AND status=? AND completed_at IS NULL""",
                   (status, receipt, when, job["incident"], job["profile"], job["attempt"], source)).rowcount
    retry_at = None
    if status == "failed":
        retry_at = when + RETRY_DELAYS[min(job["attempt"], len(RETRY_DELAYS)) - 1]
    return db.execute("""UPDATE deliveries SET status=?, receipt=?, retry_at=?, completed_at=?
                  WHERE incident=? AND profile=? AND ordinal=? AND attempt=? AND status=? AND completed_at IS NULL""",
               (status, receipt, retry_at, when, job["incident"], job["profile"], job["ordinal"], job["attempt"], source)).rowcount
