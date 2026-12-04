"""Owner-directed invitations from Erhua's authenticated private chat."""

import json
import os
import subprocess
from pathlib import Path

import comfort_settings
import ledger
import resident_delivery
import rules

ADMIN_FILE = Path.home() / ".config/qintopia-agentos/erhua-admin.json"
UNKNOWN = "这一次发送结果未确认，还没有收到对应的企微回执。"


def is_admin(event):
    try:
        admin = json.loads(ADMIN_FILE.read_text())
    except (OSError, ValueError):
        return False
    return admin == {"guid": event["guid"], "actor": event["actor"]}


def invitation(db, now, enabled_ms):
    tick = db.execute("SELECT MAX(tick) FROM batches WHERE run_id='shadow'").fetchone()[
        0
    ]
    options = []
    for row in db.execute(
        """SELECT b.area,b.context,p.low,p.high FROM batches b
           JOIN comfort_policy p ON p.area=b.area WHERE b.run_id='shadow' AND b.tick=?""",
        (tick,),
    ):
        evidence = (json.loads(row["context"] or "{}") or {}).get("evidence") or {}
        latest = evidence.get("temperature", {}).get("latest")
        if not latest or evidence.get("coverage") != "complete":
            continue
        ms, temp = latest["reported_ms"], latest["value"]
        if (
            ms > enabled_ms
            and rules.reading_is_fresh(ms, now)
            and row["low"] <= temp <= row["high"]
        ):
            options.append((ms, row["area"], temp))
    if not options:
        return None
    ms, area, temp = max(options)
    place = area + ("窗边" if area == rules.SUNROOM else "")
    endings = (
        "我的猫爪投了赞成票，想歇会儿的可以来坐坐。",
        "这个温度适合把自己摊成一张猫饼，来坐会儿呀。",
        "猫猫舒适席开张，想聊两句的来凑个桌。",
    )
    return (
        area,
        f"{place}实测 {temp:g}℃，{endings[(ms // rules.MINUTE) % len(endings)]}",
    )


def select_invitation(db, event, now):
    grant = db.execute("SELECT * FROM resident_grant WHERE id=1").fetchone()
    if (
        not grant
        or (grant["guid"], grant["room"])
        != (event["guid"], os.getenv("QIWE_HOME_GROUP"))
        or not comfort_settings.binding(db)
    ):
        return "当前居民群的投递授权与二花不匹配，这次没有发送。", None
    if not db.execute("SELECT 1 FROM runs WHERE run_id='shadow'").fetchone():
        return "暂时没有正式温度记录，这次没有发送。", None
    info = ledger.run_info(db, "shadow")
    if info["mode"] != "shadow" or info["judge_source"] != "model":
        return "暂时没有正式温度记录，这次没有发送。", None
    if any(
        rules.in_local_window(now, window)
        for window in (resident_delivery.QUIET, info["quiet"])
    ):
        return "现在是居民群静默时段，这次没有发送。", None
    selected = invitation(db, now, grant["enabled_ms"])
    if selected is None:
        return "最近 30 分钟没有可确认在舒适区内的读数，这次没有发送。", None
    return None, (grant["room"], *selected)


def handle(db, event, now, transport=resident_delivery.send, *, action):
    if not is_admin(event):
        return "这个微信账号没有二花管理员权限。"
    if action == "admin-status":
        return "你是二花的管理员，可以在私聊里指令我向居民群发送舒适区提醒。"
    if (
        action != "send-invitation"
        or not event.get("event")
        or not event.get("stable_event")
    ):
        return "这条消息缺少可核对的消息编号，这次没有发送。"
    key = (event["guid"], event["event"])
    with ledger.transaction(db):
        db.execute("""CREATE TABLE IF NOT EXISTS manual_invitations(
            guid TEXT NOT NULL, event TEXT NOT NULL, actor TEXT NOT NULL, attempt INTEGER,
            result TEXT NOT NULL, PRIMARY KEY(guid,event))""")
        previous = db.execute(
            "SELECT actor,result FROM manual_invitations WHERE guid=? AND event=?", key
        ).fetchone()
        if previous:
            return (
                previous["result"]
                if previous["actor"] == event["actor"]
                else "会话来源不匹配。"
            )
        result, selected = select_invitation(db, event, now)
        attempt = None
        if selected:
            room, area, draft = selected
            # Scheduled attempts own quarter-hour keys; both paths share cooldown history.
            attempt = now
            while (
                attempt % rules.BATCH == 0
                or db.execute(
                    "SELECT 1 FROM resident_attempts WHERE tick=?", (attempt,)
                ).fetchone()
            ):
                attempt += 1
            db.execute(
                "INSERT INTO resident_attempts(tick,area,attempted_ms) VALUES(?,?,?)",
                (attempt, area, now),
            )
        db.execute(
            "INSERT INTO manual_invitations VALUES(?,?,?,?,?)",
            (*key, event["actor"], attempt, result or UNKNOWN),
        )
    if result:
        return result
    status = "accepted"
    try:
        receipt = transport(room, draft)
    except resident_delivery.DeliveryRejected:
        status, receipt = "rejected", None
    except (OSError, ValueError, subprocess.SubprocessError):
        receipt = None
    if status == "rejected":
        result = "这一次企微明确返回发送失败。"
    elif not receipt:
        return UNKNOWN
    else:
        result = (
            f"这一次已发到「{resident_delivery.ROOM_NAME}」，企微回执号 {receipt}。"
        )
    with ledger.transaction(db):
        db.execute(
            "UPDATE resident_attempts SET status=?, receipt=? WHERE tick=?",
            (status, receipt, attempt),
        )
        db.execute(
            "UPDATE manual_invitations SET result=? WHERE guid=? AND event=?",
            (result, *key),
        )
    return result
