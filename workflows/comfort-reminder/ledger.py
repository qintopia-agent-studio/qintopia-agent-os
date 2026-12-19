"""A local decision journal; all computations end in this database."""

import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import comfort_settings
import comparison
import judge
import rules
import source

MODEL_REPLAY = "model:comparison-v5"


def connect(path):
    path = Path(path).resolve()
    # The journal may contain private feedback. Respect tighter existing permissions.
    path.touch(mode=0o600, exist_ok=True)
    db = sqlite3.connect(path, isolation_level=None, timeout=60)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.execute(comfort_settings.ATTEMPT_AREAS)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY, mode TEXT NOT NULL, quiet TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS provenance (
            run_id TEXT PRIMARY KEY REFERENCES runs, judge_source TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS quiet_changes (
            run_id TEXT REFERENCES runs, from_tick INTEGER, quiet TEXT NOT NULL,
            PRIMARY KEY(run_id,from_tick));
        CREATE TABLE IF NOT EXISTS batches (
            run_id TEXT REFERENCES runs, tick INTEGER, area TEXT, status TEXT NOT NULL,
            device TEXT, state TEXT NOT NULL, candidate TEXT, context TEXT, decision TEXT,
            PRIMARY KEY(run_id,tick,area));
        CREATE INDEX IF NOT EXISTS area_history ON batches(run_id,area,tick);
        CREATE TABLE IF NOT EXISTS comparisons (
            run_id TEXT REFERENCES runs, tick INTEGER, status TEXT NOT NULL,
            context TEXT NOT NULL, decision TEXT, PRIMARY KEY(run_id,tick));
        CREATE TABLE IF NOT EXISTS review_failures (
            run_id TEXT, tick INTEGER, stage TEXT NOT NULL, category TEXT NOT NULL,
            PRIMARY KEY(run_id,tick));
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY, run_id TEXT REFERENCES runs, area TEXT NOT NULL,
            tick INTEGER NOT NULL, recorded_at INTEGER NOT NULL, kind TEXT NOT NULL,
            fact TEXT NOT NULL, timing TEXT NOT NULL, note TEXT NOT NULL,
            UNIQUE(run_id,area,tick,recorded_at,kind,fact,timing,note));
    """)
    return db


@contextmanager
def transaction(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _feedback(db, run_id, area, tick):
    notes = db.execute(
        """SELECT area,tick,recorded_at,kind,fact,timing,note FROM feedback
           WHERE run_id=? AND area=? AND recorded_at<=? AND tick<=?
           ORDER BY recorded_at DESC,id DESC LIMIT 8""",
        (run_id, area, tick, tick),
    )
    return [dict(row) for row in notes][::-1]


def _drafts(db, run_id, tick):
    drafts = db.execute(
        """SELECT MIN(area) AS area,tick,decision FROM batches WHERE run_id=?
           AND tick<? AND decision IS NOT NULL AND json_extract(decision,'$.choice')='值得招呼'
           GROUP BY tick,decision ORDER BY tick DESC,rowid DESC LIMIT 4""",
        (run_id, tick),
    )
    return [
        {
            "area": row["area"],
            "tick": row["tick"],
            "draft": json.loads(row["decision"])["draft"],
        }
        for row in drafts
    ][::-1]


def _context(db, run_id, area, tick):
    return {
        "feedback": _feedback(db, run_id, area, tick),
        "drafts": _drafts(db, run_id, tick),
    }


def _prepare(db, run_id, tick, area, batch, previous, quiet, joint, cycle=None):
    state = json.loads(previous["state"]) if previous else {}
    visible = None
    if joint:
        contiguous = previous is not None and previous["tick"] == tick - source.BATCH_MS
        visible = comparison.snapshot(state, batch, tick, contiguous)
    if previous and (
        previous["tick"] != tick - source.BATCH_MS
        or previous["device"] != batch.device
        or previous["status"] in ("incomplete", "ambiguous")
        or (previous["status"] == "expired" and not state.get("pending"))
    ):
        rules.break_continuity(state)
    candidate, context = None, None
    if batch.status != "complete":
        rules.break_continuity(state)
        status = batch.status
    else:
        candidate = rules.evaluate(
            state, area, tick, batch.rows, quiet=quiet, cycle=cycle, archive=not joint
        )
        status = "quiet" if batch.rows else "empty"
        if joint and batch.rows and not rules.in_local_window(tick, quiet):
            status = "no_candidate"
        if candidate is not None:
            status = "ready"
            if joint and candidate.get("signal"):
                # 生成失败时，下一批仍须有新温度才能沿用短时升温证据。
                state["pending"] = {
                    "since": candidate["signal"]["reported_ms"],
                    "signal": candidate["signal"],
                }
            if not joint:
                context = _context(db, run_id, area, tick)
    if joint:
        context = {"evidence": visible}
    db.execute(
        """INSERT OR REPLACE INTO batches
        (run_id,tick,area,status,device,state,candidate,context,decision)
        VALUES (?,?,?,?,?,?,?,?,NULL)""",
        (
            run_id,
            tick,
            area,
            status,
            batch.device,
            encode(state),
            encode(candidate) if candidate else None,
            encode(context) if context else None,
        ),
    )


def _stage(db, run_id, tick, batches, quiet, mode, judge_source, joint):
    config = encode(list(quiet))
    created = db.execute(
        "INSERT OR IGNORE INTO runs VALUES (?,?,?)", (run_id, mode, config)
    )
    if created.rowcount:
        db.execute("INSERT INTO provenance VALUES (?,?)", (run_id, judge_source))
    provenance = db.execute(
        "SELECT judge_source FROM provenance WHERE run_id=?", (run_id,)
    ).fetchone()
    if not provenance or provenance["judge_source"] != judge_source:
        raise ValueError("运行的判断来源或已审样例指纹不一致，请使用独立运行标识。")
    run = db.execute("SELECT mode,quiet FROM runs WHERE run_id=?", (run_id,)).fetchone()
    if run["mode"] != mode or (mode == "replay" and run["quiet"] != config):
        raise ValueError("已有运行的模式或静默时段与本次不符。")
    last = db.execute(
        "SELECT MAX(tick) FROM batches WHERE run_id=?", (run_id,)
    ).fetchone()[0]
    if mode == "shadow":
        latest = db.execute(
            "SELECT quiet FROM quiet_changes WHERE run_id=? ORDER BY from_tick DESC LIMIT 1",
            (run_id,),
        ).fetchone()
        if config != (latest["quiet"] if latest else run["quiet"]):
            if last is not None and tick <= last:
                raise ValueError("静默时段的调整从下一个新批次起生效。")
            db.execute(
                "INSERT INTO quiet_changes VALUES (?,?,?)", (run_id, tick, config)
            )
    if last is not None and tick < last:
        if db.execute(
            "SELECT 1 FROM batches WHERE run_id=? AND tick=?", (run_id, tick)
        ).fetchone():
            return
        raise ValueError("不能在已完成的时间线中插入过去的批次。")
    if last is not None and last < tick:
        if mode == "replay" and (
            tick - last != source.BATCH_MS
            or db.execute(
                "SELECT 1 FROM batches WHERE run_id=? AND tick=? AND status IN ('ready','pending')",
                (run_id, last),
            ).fetchone()
        ):
            raise ValueError("回放需要依序完成每个批次，待判批次可重试。")
        db.execute(
            "UPDATE batches SET status='expired' WHERE run_id=? AND tick<? AND status IN ('ready','pending')",
            (run_id, tick),
        )
        db.execute(
            "UPDATE comparisons SET status='expired' WHERE run_id=? AND tick<? AND status='pending'",
            (run_id, tick),
        )
        # A retry of an incomplete current tick can still need the previous state.
        # Historical reports retain evidence and decisions but do not duplicate the
        # rolling raw-temperature buffer in every quarter-hour entry.
        db.execute(
            """UPDATE batches SET state='{}' WHERE run_id=? AND tick=(
               SELECT MAX(tick) FROM batches WHERE run_id=? AND tick<?)""",
            (run_id, run_id, last),
        )
    if db.execute(
        "SELECT 1 FROM comparisons WHERE run_id=? AND tick=?", (run_id, tick)
    ).fetchone():
        return
    for area in source.AREAS:
        existing = db.execute(
            "SELECT status FROM batches WHERE run_id=? AND tick=? AND area=?",
            (run_id, tick, area),
        ).fetchone()
        if existing and not (
            mode == "shadow"
            and existing["status"] == "incomplete"
            and batches[area].status == "complete"
        ):
            continue
        previous = db.execute(
            """SELECT tick,status,state,device FROM batches
               WHERE run_id=? AND tick<? AND area=? ORDER BY tick DESC LIMIT 1""",
            (run_id, tick, area),
        ).fetchone()
        cycle = None
        if joint and mode == "shadow" and run_id == "shadow":
            cycle = comfort_settings.cycle(db, area, tick)
        elif joint:
            last = db.execute(
                """SELECT MAX(json_extract(decision,'$.simulated_ms')) FROM batches
                   WHERE run_id=? AND area=? AND tick>=? AND tick<? AND status='decided'
                   AND json_extract(candidate,'$.kind') IN ('first','repeat')""",
                (run_id, area, rules.day_start(tick), tick),
            ).fetchone()[0]
            cycle = rules.default_cycle(area, last)
        _prepare(db, run_id, tick, area, batches[area], previous, quiet, joint, cycle)


def _freeze_group_context(db, run_id, tick, area):
    """Commit the exact shared-group context before calling a fallible model."""
    with transaction(db):
        row = db.execute(
            "SELECT context FROM batches WHERE run_id=? AND tick=? AND area=? AND status='ready'",
            (run_id, tick, area),
        ).fetchone()
        if row is None:
            return
        context = json.loads(row["context"])
        for earlier in db.execute(
            """SELECT area,decision FROM batches WHERE run_id=? AND tick=?
               AND area<>? AND decision IS NOT NULL ORDER BY rowid""",
            (run_id, tick, area),
        ):
            draft = json.loads(earlier["decision"])["draft"]
            if draft:
                context["drafts"].append(
                    {"area": earlier["area"], "tick": tick, "draft": draft}
                )
        context["drafts"] = context["drafts"][-4:]
        db.execute(
            "UPDATE batches SET context=?,status='pending' WHERE run_id=? AND tick=? AND area=?",
            (encode(context), run_id, tick, area),
        )


def _suppression(candidate, mode, quiet, as_of=None):
    if mode == "shadow" or as_of is not None:
        now = source.now_ms() if mode == "shadow" else as_of
        if rules.in_local_window(now, quiet):
            return "quiet"
        if (
            candidate["tick"] != now - now % source.BATCH_MS
            or not rules.reading_is_fresh(candidate["reported_ms"], now)
        ):
            return "expired"
    return None


def _freeze_comparison(db, run_id, tick, mode, quiet, as_of):
    key = (run_id, tick)
    if db.execute(
        "SELECT 1 FROM comparisons WHERE run_id=? AND tick=?", key
    ).fetchone():
        return
    rows = db.execute(
        "SELECT area,status,context,candidate FROM batches WHERE run_id=? AND tick=?",
        key,
    ).fetchall()
    # A tick written by the previous version may already have an area decision.
    # Preserve it and never create a second draft during an upgrade.
    if not all("evidence" in json.loads(row["context"] or "{}") for row in rows):
        db.execute(
            "UPDATE batches SET status='expired' WHERE run_id=? AND tick=? AND status IN ('ready','pending')",
            key,
        )
        return
    areas, candidates = {}, {}
    for row in rows:
        area = row["area"]
        areas[area] = json.loads(row["context"])["evidence"]
        if row["status"] != "ready":
            continue
        candidate = json.loads(row["candidate"])
        status = _suppression(candidate, mode, quiet, as_of)
        if status is None:
            candidates[area] = candidate
        db.execute(
            "UPDATE batches SET status=? WHERE run_id=? AND tick=? AND area=?",
            (status or "pending", *key, area),
        )
    if not candidates:
        return
    if mode == "shadow" and run_id == "shadow" and db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='resident_attempts'"
    ).fetchone():
        drafts = [
            dict(row)
            for row in db.execute(
                """
            SELECT a.area,a.tick,json_extract(c.decision,'$.draft') AS draft
            FROM resident_attempts a JOIN comparisons c ON c.tick=a.tick AND c.run_id=?
            WHERE a.status='accepted' AND a.receipt<>'' AND a.tick<?
            ORDER BY a.tick DESC LIMIT 4""",
                (run_id, tick),
            )
        ][::-1]
    else:
        drafts = _drafts(db, run_id, tick)
    feedback = [
        f
        for area in source.AREAS
        for f in _feedback(db, run_id, area, tick)
        if f["fact"] in ("确认", "否认") or f["timing"] != "未知"
    ]
    context = {
        "tick": tick,
        "snapshot_ms": as_of if mode == "replay" else source.now_ms(),
        "areas": areas,
        "candidates": candidates,
        "due": {area: c["kind"] for area, c in candidates.items()},
        "last_mentioned": drafts[-1] if drafts else None,
        "drafts": drafts,
        "feedback": sorted(feedback, key=lambda f: f["recorded_at"]),
    }
    db.execute(
        "INSERT INTO comparisons VALUES (?,?,'pending',?,NULL)", (*key, encode(context))
    )


def _review_comparison(db, run_id, tick, decide, mode, quiet):
    key = (run_id, tick)
    with transaction(db):
        row = db.execute(
            "SELECT context FROM comparisons WHERE run_id=? AND tick=? AND status='pending'",
            key,
        ).fetchone()
        if row is None:
            return
        context = json.loads(row["context"])
        as_of = context.get("snapshot_ms")
        candidates = context["candidates"]
        status = next(
            (
                s
                for c in candidates.values()
                if (s := _suppression(c, mode, quiet, as_of))
            ),
            None,
        )
        decision = None
        if status is None:
            stage = "generate"
            try:
                raw = decide(context)
                stage = "validate"
                output = judge.validate_comparison(context, raw)
            except Exception as exc:
                db.execute(
                    "INSERT OR REPLACE INTO review_failures VALUES (?,?,?,?)",
                    (*key, stage, type(exc).__name__),
                )
                # 保留已经冻结的待判批次，错误详情和模型原文都不写入账本。
                db.commit()
                raise
            status = next(
                (
                    s
                    for c in candidates.values()
                    if (s := _suppression(c, mode, quiet, as_of))
                ),
                None,
            )
            if status is None:
                decision = output
                if mode != "shadow" or run_id != "shadow":
                    simulated = as_of or tick
                    for c in candidates.values():
                        if c["kind"] == "repeat":
                            simulated = max(simulated, rules.due_at(c["cycle"]))
                    decision["simulated_ms"] = simulated
        for area, candidate in candidates.items():
            state = json.loads(
                db.execute(
                    "SELECT state FROM batches WHERE run_id=? AND tick=? AND area=?",
                    (*key, area),
                ).fetchone()[0]
            )
            if decision is not None:
                rules.apply_decision(state, candidate, decision)
            elif status == "quiet":
                state.pop("pending", None)
            db.execute(
                "UPDATE batches SET state=?,status=?,decision=? WHERE run_id=? AND tick=? AND area=?",
                (
                    encode(state),
                    status or "decided",
                    encode(decision) if decision is not None else None,
                    *key,
                    area,
                ),
            )
        db.execute(
            "UPDATE comparisons SET status=?,decision=? WHERE run_id=? AND tick=?",
            (status or "decided", encode(decision) if decision else None, *key),
        )


def run_tick(
    db,
    run_id,
    tick,
    batches,
    *,
    quiet,
    decide=None,
    group_decide=None,
    mode="replay",
    judge_source="model",
):
    """Freeze evidence, then commit each review once. A failed review remains retryable."""
    if (
        not isinstance(run_id, str)
        or not run_id.strip()
        or len(run_id) > 128
        or type(tick) is not int
        or tick <= 0
        or tick % source.BATCH_MS
        or mode not in ("replay", "shadow")
        or (decide is None) == (group_decide is None)
        or not isinstance(judge_source, str)
        or not (
            judge_source == "model"
            or (
                mode == "replay"
                and group_decide is not None
                and judge_source == MODEL_REPLAY
            )
            or (
                mode == "replay"
                and re.fullmatch(r"reviewed:[0-9a-f]{64}", judge_source)
            )
        )
        or len(quiet) != 2
        or any(type(t) is not int or not 0 <= t < 1440 for t in quiet)
        or quiet[0] == quiet[1]
        or set(batches) != set(source.AREAS)
    ):
        raise ValueError("无效的运行标识、批次、区域或静默时段。")
    if mode == "shadow" and tick != source.current_tick():
        raise ValueError("当前静默运行不能回放过时批次。")
    joint = group_decide is not None
    as_of = batches[source.AREAS[0]].as_of_ms
    with transaction(db):
        _stage(db, run_id, tick, batches, quiet, mode, judge_source, joint)
        if joint:
            _freeze_comparison(db, run_id, tick, mode, quiet, as_of)
    if joint:
        _review_comparison(db, run_id, tick, group_decide, mode, quiet)
        return records(db, run_id, tick=tick)
    for area in source.AREAS:
        _freeze_group_context(db, run_id, tick, area)
        with transaction(db):
            row = db.execute(
                "SELECT * FROM batches WHERE run_id=? AND tick=? AND area=? AND status='pending'",
                (run_id, tick, area),
            ).fetchone()
            if row is None:
                continue
            candidate = json.loads(row["candidate"])
            state = json.loads(row["state"])
            decision = None
            status = _suppression(candidate, mode, quiet)
            if status is None:
                output = decide(candidate, json.loads(row["context"]))
                status = _suppression(candidate, mode, quiet)
                if status is None:
                    decision = judge.validate(candidate, output)
                    rules.apply_decision(state, candidate, decision)
                    status = "decided"
            if status == "quiet":
                state.pop("pending", None)
            db.execute(
                """UPDATE batches SET state=?,decision=?,status=?
                   WHERE run_id=? AND tick=? AND area=?""",
                (
                    encode(state),
                    encode(decision) if decision else None,
                    status,
                    run_id,
                    tick,
                    area,
                ),
            )
    return records(db, run_id, tick=tick)


def run_info(db, run_id):
    row = db.execute(
        """SELECT mode,COALESCE((SELECT c.quiet FROM quiet_changes c
               WHERE c.run_id=r.run_id ORDER BY from_tick DESC LIMIT 1),r.quiet) AS quiet,
               judge_source FROM runs r LEFT JOIN provenance USING (run_id)
           WHERE r.run_id=?""",
        (run_id,),
    ).fetchone()
    if row is None:
        raise ValueError("未知运行。")
    return {
        "mode": row["mode"],
        "quiet": json.loads(row["quiet"]),
        "judge_source": row["judge_source"] or "unknown",
    }


def records(db, run_id, *, tick=None):
    sql = """SELECT b.area,b.tick,b.status,b.candidate,b.context,b.decision,
             COALESCE((SELECT c.quiet FROM quiet_changes c
               WHERE c.run_id=b.run_id AND c.from_tick<=b.tick
               ORDER BY c.from_tick DESC LIMIT 1),r.quiet) AS quiet
             FROM batches b JOIN runs r USING(run_id) WHERE b.run_id=?"""
    params = [run_id]
    if tick is not None:
        sql += " AND tick=?"
        params.append(tick)
    rows = db.execute(sql + " ORDER BY tick,area", params)
    return [
        dict(
            area=r["area"],
            tick=r["tick"],
            status=r["status"],
            quiet=json.loads(r["quiet"]),
            **{
                k: json.loads(r[k]) if r[k] else None
                for k in ("candidate", "context", "decision")
            },
        )
        for r in rows
    ]


def comparisons(db, run_id, tick=None):
    sql = "SELECT tick,status,context,decision FROM comparisons WHERE run_id=?"
    params = [run_id]
    if tick is not None:
        sql += " AND tick=?"
        params.append(tick)
    return [
        {
            "tick": tick_ms,
            "status": status,
            "context": json.loads(context),
            "decision": json.loads(decision) if decision else None,
        }
        for tick_ms, status, context, decision in db.execute(
            sql + " ORDER BY tick", params
        )
    ]


def add_feedback(
    db,
    run_id,
    area,
    event_tick,
    *,
    kind,
    fact="未知",
    timing="未知",
    note="",
    known_at=None,
):
    """Append an attributed observation; never rewrite the original decision/context."""
    if known_at is None:
        known_at = source.now_ms()
    if (
        area not in source.AREAS
        or type(event_tick) is not int
        or event_tick <= 0
        or type(known_at) is not int
        or known_at < event_tick
        or kind not in ("candidate", "missed")
        or fact not in ("确认", "否认", "未知")
        or timing not in ("早了", "正好", "晚了", "未知")
        or not isinstance(note, str)
        or len(note) > 600
    ):
        raise ValueError("现场反馈的区域、事实、时机或时间无效。")
    with transaction(db):
        if not db.execute("SELECT 1 FROM runs WHERE run_id=?", (run_id,)).fetchone():
            raise ValueError("未知运行。")
        if (
            kind == "candidate"
            and not db.execute(
                """SELECT 1 FROM batches WHERE run_id=? AND tick=? AND area=? AND candidate IS NOT NULL""",
                (run_id, event_tick, area),
            ).fetchone()
        ):
            raise ValueError("此区域和时点没有对应的候选，可登记为漏报。")
        db.execute(
            """INSERT OR IGNORE INTO feedback
               (run_id,area,tick,recorded_at,kind,fact,timing,note) VALUES (?,?,?,?,?,?,?,?)""",
            (run_id, area, event_tick, known_at, kind, fact, timing, note),
        )


def feedbacks(db, run_id):
    rows = db.execute(
        """SELECT area,tick,recorded_at,kind,fact,timing,note FROM feedback
           WHERE run_id=? ORDER BY recorded_at,id""",
        (run_id,),
    )
    return [dict(r) for r in rows]
