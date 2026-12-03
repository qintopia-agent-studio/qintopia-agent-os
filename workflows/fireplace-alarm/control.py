"""Administrator-only, fixed-scope fireplace capability control. No chat/tool registration."""

import argparse
import json
import os
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import binding
import state


def public_delivery(row):
    result = dict(row)
    receipt = result.pop('receipt')
    if result['status'] == 'accepted' and result['intent_at'] is not None:
        identifier = binding.message_id(result['profile'], receipt)
        if identifier is not None:
            result['message_id'] = identifier
    return result


def latest_incident(db):
    last = db.execute("SELECT id,active,closed_at FROM incidents ORDER BY id DESC LIMIT 1").fetchone()
    if not last:
        return None
    routes = {profile: [] for profile in state.PROFILES}
    for row in db.execute("""SELECT incident,profile,kind,ordinal,delivery_generation AS generation,
              attempt,status,push_id,received_at,reported_at,started_at AS reserved_at,intent_at,
              launched_at,completed_at,receipt FROM deliveries WHERE profile IN (?,?)
              AND (incident=? OR (kind='recovery' AND covers_through=?)) ORDER BY incident,ordinal""",
              (*state.PROFILES, last['id'], last['id'])):
        routes[row['profile']].append(public_delivery(row))
    return dict(last, routes=routes)


def status(path, clock, resolve):
    mounts, drill, incident, once = {}, None, None, []
    readiness = "not_initialized"
    if Path(path).exists():
        with closing(state.connect(path, readonly=True)) as db, state.transaction(db, write=False):
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            current = {r[1] for r in db.execute("PRAGMA table_info(drill_routes)")}
            if {"mounts", "drills"} <= tables and "attempt" in current and "delivery_generation" in {
                    c[1] for c in db.execute("PRAGMA table_info(deliveries)")}:
                readiness = "initialized" if 'anan_once' in tables else 'upgrade_required'
                if 'anan_once' in tables:
                    once = [dict(r) for r in db.execute('''SELECT kind,generation,push_id,reported_at,received_at,
                        hazards,phase,create_at,job_id,released_at,expires FROM anan_once ORDER BY rowid DESC LIMIT 10''')]
                incident = latest_incident(db)
                mounts = {r["profile"]: r for r in db.execute("SELECT * FROM mounts")}
                last = db.execute("SELECT id,armed,expires,consumed,cancelled_at,push_id,received_at FROM drills ORDER BY id DESC LIMIT 1").fetchone()
                if last:
                    drill = dict(last)
                    drill["state"] = ("cancelled" if last["cancelled_at"] is not None else
                                      "consumed" if last["consumed"] is not None else
                                      "expired" if last["expires"] <= clock() else "armed")
                    expired = last["expires"] <= clock()
                    drill["routes"] = {r["profile"]: public_delivery(r) for r in db.execute("""SELECT profile,generation,attempt,status,intent_at,launched_at,completed_at,receipt
                                       FROM drill_routes WHERE drill=? AND profile IN (?,?)""", (last["id"], *state.PROFILES))}
                    if expired:
                        for route in drill["routes"].values():
                            if route["status"] in ("ready", "reserved") and route["intent_at"] is None and route["launched_at"] is None:
                                route["status"] = "expired"
            elif tables:
                readiness = "upgrade_required"
    rows = []
    for profile in state.PROFILES:
        row = mounts.get(profile)
        try:
            proof, expires, _ = resolve(profile, clock())
        except binding.Unavailable:
            proof, expires = None, 0
        now = clock()
        verified = bool(proof and expires > now)
        granted = bool(row and row["binding"] and row["expires"] > now)
        mounted = bool(row and row["mounted"])
        rows.append(dict(profile=profile, group=binding.GROUPS[profile], generation=row["generation"] if row else 0,
                         mounted=mounted, granted=granted, channel="verified" if verified else "unavailable",
                         enabled=bool(verified and granted and mounted and proof == row["binding"])))
    print(json.dumps(dict(database=readiness, profiles=rows, anan_once=once, latest_incident=incident, latest_drill=dict(drill) if drill else None), ensure_ascii=False))


def main(argv=None, *, path=state.DATABASE, clock=state.now_ms, resolve=binding.resolve):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("mount", "unmount", "grant", "revoke"):
        actions.add_parser(action).add_argument("profile", choices=state.PROFILES)
    actions.add_parser("drill").add_argument("--seconds", required=True, type=int)
    actions.add_parser("status")
    args = parser.parse_args(argv)
    if args.action != "status" and path == state.DATABASE and os.geteuid() != 0:
        raise ValueError("host administrator required")
    if args.action == "status":
        return status(path, clock, resolve)
    with closing(state.connect(path, create=True)) as db:
        state.initialize(db, clock())
        if args.action == "drill":
            state.arm_drill(db, clock, args.seconds)
        else:
            with state.profile_fence(db, args.profile):
                proof, expires = None, 0
                if args.action == "grant":
                    proof, expires, _ = resolve(args.profile, clock())
                state.change_mount(db, args.profile, args.action, clock, proof, expires)


if __name__ == "__main__":
    try:
        main()
    except ValueError as err:
        sys.exit(str(err))
