"""Local operator entry point for Erhua's silent decisions. All times are Beijing."""

import argparse
import hashlib
import json
import os
import re
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import judge
import ledger
import source

BEIJING = timezone(timedelta(hours=8))


def tick_ms(text):
    try:
        dt = datetime.strptime(text, "%Y-%m-%dT%H:%M")
    except ValueError as exc:
        raise argparse.ArgumentTypeError("使用北京时间 YYYY-MM-DDTHH:MM") from exc
    if dt.minute % 15:
        raise argparse.ArgumentTypeError("批次须对齐 15 分钟")
    return int(dt.replace(tzinfo=BEIJING).timestamp()) * 1000


def quiet_hours(text):
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d-(?:[01]\d|2[0-3]):[0-5]\d", text):
        raise argparse.ArgumentTypeError("静默时段须为 HH:MM-HH:MM（北京时间）")
    bounds = tuple(int(clock[:2]) * 60 + int(clock[3:]) for clock in text.split("-"))
    if bounds[0] == bounds[1]:
        raise argparse.ArgumentTypeError("请明确静默开始和结束时间")
    return bounds


def recorded_judge(path, start, end):
    entries = {}
    contents = path.read_bytes()
    for row in json.loads(contents):
        tick = tick_ms(row["time"])
        key = tick, row["area"]
        if not start < tick <= end or key in entries or key[1] not in source.AREAS:
            raise ValueError("回放样例含重复、越界或未知区域")
        entries[key] = {field: row[field] for field in ("choice", "reason", "draft")}

    def decide(candidate, context):
        return entries.get(
            (candidate["tick"], candidate["area"]),
            {
                "choice": "略过",
                "reason": "对照样例在此批没有指定草稿或再观察。",
                "draft": "",
            },
        )

    return decide, entries, "reviewed:" + hashlib.sha256(contents).hexdigest()


def require_grant():
    if (
        os.getenv("QINTOPIA_PROFILE_ID") != "erhua"
        or os.getenv("QINTOPIA_ERHUA_COMFORT_ENABLED") != "1"
    ):
        raise PermissionError("当前任务未启用二花舒适区域试判授权。")


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--db", type=Path, required=True, help="此工作流专用的本地账本")
    cli.add_argument("--run", required=True, help="同次回放或同一持续试跑复用此标识")
    sub = cli.add_subparsers(dest="action", required=True)
    shadow = sub.add_parser("shadow", help="只处理当前刚结束的一批，保存本地草稿")
    shadow.add_argument("--quiet", type=quiet_hours, required=True)
    replay = sub.add_parser("replay", help="北京时段 [start,end) 上报的离线回放")
    replay.add_argument("--start", type=tick_ms, required=True)
    replay.add_argument("--end", type=tick_ms, required=True)
    replay.add_argument("--quiet", type=quiet_hours, required=True)
    method = replay.add_mutually_exclusive_group(required=True)
    method.add_argument(
        "--decisions", type=Path, help="使用已审核的 JSON 样例，零模型调用"
    )
    method.add_argument(
        "--model", action="store_true", help="显式使用已配置的二花文本模型"
    )
    sub.add_parser("report", help="输出时间线及现场反馈")
    fb = sub.add_parser("feedback", help="登记一次现场核实或漏报")
    fb.add_argument("--time", type=tick_ms, required=True, help="对应批次的结束时刻")
    fb.add_argument("--area", choices=source.AREAS, required=True)
    fb.add_argument("--kind", choices=("candidate", "missed"), required=True)
    fb.add_argument("--fact", choices=("确认", "否认", "未知"), default="未知")
    fb.add_argument(
        "--timing", choices=("早了", "正好", "晚了", "未知"), default="未知"
    )
    fb.add_argument("--note", default="")
    return cli


def main(argv=None):
    args = parser().parse_args(argv)
    if args.action == "shadow" or getattr(args, "model", False):
        require_grant()
    if args.action in ("feedback", "report") and not args.db.is_file():
        raise ValueError("此账本尚不存在")
    os.umask(0o077)
    with closing(ledger.connect(args.db)) as db:
        if args.action == "report":
            return {
                "run": ledger.run_info(db, args.run),
                "records": ledger.records(db, args.run),
                "comparisons": ledger.comparisons(db, args.run),
                "failures": [
                    dict(row)
                    for row in db.execute(
                        "SELECT tick,stage,category FROM review_failures WHERE run_id=? ORDER BY tick",
                        (args.run,),
                    )
                ],
                "feedback": ledger.feedbacks(db, args.run),
            }
        if args.action == "feedback":
            ledger.add_feedback(
                db,
                args.run,
                args.area,
                args.time,
                kind=args.kind,
                fact=args.fact,
                timing=args.timing,
                note=args.note,
            )
            return {"recorded": True}

        expected = {}
        judge_source = "model"
        decide = None
        if args.action == "replay":
            if args.end <= args.start or args.end > source.current_tick():
                raise ValueError("需要截止于最后一个完整批次或更早的正向时段")
            ticks = range(args.start + source.BATCH_MS, args.end + 1, source.BATCH_MS)
            if args.model:
                judge_source = ledger.MODEL_REPLAY
            if args.decisions:
                decide, expected, judge_source = recorded_judge(
                    args.decisions, args.start, args.end
                )
        else:
            ticks = (source.current_tick(),)
        devices = source.registered_devices() if args.action == "shadow" else None
        matched = set()
        summary = {"batches": 0, "judgments": 0, "drafts": 0, "incomplete_areas": 0}
        with source.connect() as pg:
            for tick in ticks:
                batches = source.read_batch(
                    pg,
                    tick,
                    mode="as_of"
                    if args.action == "replay" and args.model
                    else args.action,
                    devices=devices,
                    wait_seconds=60 if args.action == "shadow" else 0,
                )
                rows = ledger.run_tick(
                    db,
                    args.run,
                    tick,
                    batches,
                    quiet=args.quiet,
                    decide=decide,
                    group_decide=judge.judge_comparison if decide is None else None,
                    mode=args.action,
                    judge_source=judge_source,
                )
                summary["batches"] += 1
                for r in rows:
                    summary["incomplete_areas"] += (
                        batches[r["area"]].status != "complete"
                    )
                    if not r["decision"]:
                        continue
                    key = tick, r["area"]
                    if key in expected and r["decision"] == expected[key]:
                        matched.add(key)
                    if decide is not None:
                        summary["judgments"] += 1
                        summary["drafts"] += r["decision"]["choice"] == "值得招呼"
                if decide is None:
                    review = ledger.comparisons(db, args.run, tick)
                    summary["judgments"] += bool(review and review[0]["decision"])
                    summary["drafts"] += bool(
                        review and review[0]["decision"] and review[0]["decision"]["draft"]
                    )
        missing = expected.keys() - matched
        if missing:
            raise ValueError(
                f"回放有 {len(missing)} 项已审样例未得到对应判断；用 report 查看证据"
            )
        return {**summary, "judge_source": judge_source}


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except Exception as exc:  # noqa: BLE001 - redact failures at the operator CLI boundary.
        # Database driver and transport error strings can contain connection details.
        print(f"静默提醒执行未完成：{type(exc).__name__}", file=sys.stderr)
        sys.exit(1)
