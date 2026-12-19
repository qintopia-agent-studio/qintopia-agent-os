"""Scoped resident reminder settings and authenticated direct-chat administration."""

import json
import math
import re
import secrets
import sqlite3
import time
import unicodedata
from contextlib import closing, contextmanager
from pathlib import Path

import rules

STATE = Path.home() / ".local/state/qintopia-agentos/erhua-comfort/ledger.sqlite3"
DEFAULTS = rules.DEFAULTS
ATTEMPT_AREAS = """CREATE TABLE IF NOT EXISTS resident_attempt_areas (
    tick INTEGER REFERENCES resident_attempts, area TEXT NOT NULL, kind TEXT NOT NULL,
    PRIMARY KEY(tick,area))"""
SCHEMA = """
CREATE TABLE IF NOT EXISTS comfort_binding (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), guid TEXT NOT NULL, room TEXT NOT NULL, owner TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS comfort_policy (
    area TEXT PRIMARY KEY, low REAL NOT NULL, high REAL NOT NULL, minutes INTEGER NOT NULL, version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS comfort_members (
    code TEXT PRIMARY KEY, actor TEXT NOT NULL UNIQUE, label TEXT NOT NULL, role TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS comfort_proposals (
    actor TEXT PRIMARY KEY, code TEXT NOT NULL, area TEXT NOT NULL, low REAL NOT NULL, high REAL NOT NULL,
    minutes INTEGER NOT NULL, version INTEGER NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS comfort_selection (
    actor TEXT PRIMARY KEY, code TEXT NOT NULL, role TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS comfort_owner_requests (
    code TEXT PRIMARY KEY, guid TEXT NOT NULL, room TEXT NOT NULL, actor TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS comfort_actions (
    guid TEXT NOT NULL, event TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, result TEXT NOT NULL,
    at_ms INTEGER NOT NULL, PRIMARY KEY(guid,event));
"""


def open_state():
    db = sqlite3.connect(
        STATE.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=10
    )
    db.row_factory = sqlite3.Row
    return db


def bind(db, account=None, request=None):
    """Operator-only bootstrap after resolving the owner's real QiWe identity."""
    db.executescript(SCHEMA)
    with write(db):
        grant = db.execute("SELECT guid,room FROM resident_grant WHERE id=1").fetchone()
        if not grant:
            raise ValueError("请先核实居民群投递授权")
        if request:
            row = db.execute(
                """SELECT actor FROM comfort_owner_requests WHERE code=? AND guid=? AND room=?
                             AND expires>?""",
                (request, *grant, time.time_ns() // 1_000_000),
            ).fetchone()
            if not row:
                raise ValueError("该私聊绑定申请无效或已过期")
            account = row[0]
        if not account or not account.strip() or account != account.strip():
            raise ValueError("需要已核实的企微账号")
        binding = (*grant, account)
        old = db.execute("SELECT guid,room,owner FROM comfort_binding").fetchone()
        if old and tuple(old) != binding:
            raise ValueError("已有其他负责人或目标群，需要另行核对")
        db.execute("INSERT OR IGNORE INTO comfort_binding VALUES(1,?,?,?)", binding)
        db.execute("DELETE FROM comfort_owner_requests")
        db.executemany(
            "INSERT OR IGNORE INTO comfort_policy VALUES(?,?,?,?,1)",
            [(area, *values) for area, values in DEFAULTS.items()],
        )


@contextmanager
def write(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def configured_binding(db):
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='comfort_binding'"
    ).fetchone():
        return None
    return db.execute("SELECT * FROM comfort_binding WHERE singleton=1").fetchone()


def binding(db):
    if not configured_binding(db):
        return None
    return db.execute("""SELECT b.* FROM comfort_binding b JOIN resident_grant g
                       ON g.id=1 AND g.guid=b.guid AND g.room=b.room""").fetchone()


def policy(db, area):
    return db.execute("SELECT * FROM comfort_policy WHERE area=?", (area,)).fetchone()


def cycle(db, area, tick):
    active = rules.default_cycle(area)
    if binding(db):
        row = policy(db, area)
        active.update({k: row[k] for k in ("low", "high", "minutes", "version")})
    elif not db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='resident_attempts'"
    ).fetchone():
        return active
    # 新记录按关联表取区，旧记录按原单区字段及当时冻结的候选识别。
    rows = db.execute(
        """SELECT a.attempted_ms,a.status,a.receipt,x.kind,b.candidate
           FROM resident_attempts a LEFT JOIN resident_attempt_areas x ON x.tick=a.tick
           LEFT JOIN batches b ON b.run_id='shadow' AND b.tick=a.tick AND b.area=?
           WHERE COALESCE(x.area,a.area)=? AND (a.attempted_ms>=? OR a.status='unconfirmed')
           ORDER BY a.attempted_ms DESC""",
        (area, area, rules.day_start(tick)),
    )
    for ms, status, receipt, kind, raw in rows:
        if status == "unconfirmed" and ms + active["minutes"] * rules.MINUTE > tick:
            active.setdefault("uncertain", ms)
        if status != "accepted" or not receipt:
            continue
        if not kind and raw:
            old = json.loads(raw)
            # 旧版 aside 也可能在舒适区之外；有冻结读数时不能靠名称猜测。
            frozen = old.get("cycle")
            # 旧续提醒按当时两端均含的区间发出，不追溯改写其回执。
            if frozen and old["kind"] == "repeat":
                if not frozen["low"] <= old["temperature"] <= frozen["high"]:
                    continue
            elif not rules.comfortable(
                area, old["temperature"], frozen or rules.default_cycle(area)
            ):
                continue
        if kind not in ("warming", "sun"):
            active["last"] = ms
            break
    return active


def describe(area, low, high, minutes):
    bounds = "下限不含，上限含" if area == rules.FIREPLACE else "两端含"
    return f"{area} {low:g}–{high:g}℃（{bounds}），每 {minutes} 分钟一次"


def number(value):
    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", value):
        return float(value)
    digits = "零一二三四五六七八九"
    value = value.replace("两", "二")
    if value in digits and len(value) == 1:
        return digits.index(value)
    left, sep, right = value.partition("十")
    if (
        sep
        and (not left or len(left) == 1 and left in digits)
        and (not right or len(right) == 1 and right in digits)
    ):
        return (digits.index(left) if left else 1) * 10 + (
            digits.index(right) if right else 0
        )
    raise ValueError("请用数字填写温度和间隔")


NUM = r"(?:[+-]?\d+(?:\.\d+)?|[一二两三四五六七八九十]+)"
PERIOD = re.compile(rf"(?:每隔?|间隔)\s*({NUM})\s*(小时|分钟)")
RANGE = re.compile(
    rf"({NUM})\s*(?:℃|°C|度)?\s*(?:到|至|[-~–—])\s*({NUM})\s*(?:℃|°C|度)?",
    re.IGNORECASE,
)


def change(db, text, actor, now):
    areas = [
        a
        for a, hints in (
            (rules.FIREPLACE, ("一楼", "1楼", "壁炉")),
            (rules.SUNROOM, ("三楼", "3楼", "晴窗")),
        )
        if any(h in text for h in hints)
    ]
    text = re.sub(r"每(隔?)(小时|分钟)", r"每\1一\2", text)
    span, period = RANGE.findall(text), PERIOD.findall(text)
    if (
        len(areas) != 1
        or len(span) > 1
        or len(period) > 1
        or not (span or period)
        or not period
        and re.search(r"小时|分钟|间隔", text)
        or not span
        and re.search(r"范围|温度.{0,4}(?:改|设)", text)
    ):
        return "请一次说一个地点，例如“把三楼舒适范围改为24到30度，每两小时提醒一次”。"
    area = areas[0]
    row = policy(db, area)
    low, high, minutes = row["low"], row["high"], row["minutes"]
    if span:
        low, high = map(number, span[0])
    if period:
        n, unit = period[0]
        minutes = number(n) * (60 if unit == "小时" else 1)
    if not (
        math.isfinite(low)
        and math.isfinite(high)
        and low < high
        and 0 < minutes < 2**53
        and int(minutes) == minutes
    ):
        return "温度下限须低于上限，间隔请用正整数分钟。"
    minutes = int(minutes)
    if (low, high, minutes) == (row["low"], row["high"], row["minutes"]):
        return "当前已是 " + describe(area, low, high, minutes)
    code = secrets.token_hex(4)
    db.execute(
        "INSERT OR REPLACE INTO comfort_proposals VALUES(?,?,?,?,?,?,?,?)",
        (
            actor,
            code,
            area,
            low,
            high,
            minutes,
            row["version"],
            now + 15 * rules.MINUTE,
        ),
    )
    return f"拟将{describe(area, low, high, minutes)}。原设置为{describe(area, row['low'], row['high'], row['minutes'])}。请在15分钟内回复“确认提醒 {code}”。"


def process(db, event, timer_active, now):
    actor, guid = event["actor"], event["guid"]
    text = unicodedata.normalize("NFKC", event["text"]).strip().rstrip("。？！?!")
    bound = binding(db)
    if not bound or bound["guid"] != guid:
        return "舒适区管理尚未绑定到这个账号。"
    owner = bound["owner"] == actor
    member = db.execute(
        "SELECT * FROM comfort_members WHERE actor=?", (actor,)
    ).fetchone()
    manager = owner or (member and member["role"] == "manager")
    if text in ("申请管理舒适区提醒", "申请管理舒适区", "申请舒适区提醒管理权限"):
        if manager:
            return "你已经可以管理舒适区提醒。"
        if not member:
            code = secrets.token_hex(4)
            label = (
                "".join(ch for ch in event.get("label", "") if ch.isprintable())[:40]
                or "未命名"
            )
            db.execute(
                "INSERT INTO comfort_members VALUES(?,?,?,'pending')",
                (code, actor, label),
            )
        else:
            code = member["code"]
        return f"已登记申请 {code}，负责人可在私聊里核对并批准。"
    if text in ("谁能改提醒", "查看提醒管理员", "查看提醒申请", "查看舒适区管理员"):
        if not owner:
            return "只有负责人能查看授权名单。"
        roles = ("pending",) if "申请" in text else ("pending", "manager")
        rows = [
            r
            for r in db.execute(
                "SELECT label,code,role FROM comfort_members ORDER BY label,code"
            )
            if r["role"] in roles
        ]
        db.execute("DELETE FROM comfort_selection WHERE actor=?", (actor,))
        if len(rows) == 1:
            db.execute(
                "INSERT INTO comfort_selection VALUES(?,?,?,?)",
                (actor, rows[0]["code"], rows[0]["role"], now + 15 * rules.MINUTE),
            )
        return "负责人是你。" + (
            "；".join(
                f"{r[0]}（{r[1]}，{'已授权' if r[2] == 'manager' else '待审批'}）"
                for r in rows
            )
            or "目前没有同事授权或申请。"
        )
    if text in ("同意刚才这条申请", "取消他的权限"):
        if not owner:
            return "只有负责人能批准或撤销。"
        expected = "pending" if text.startswith("同意") else "manager"
        selected = db.execute(
            "SELECT code FROM comfort_selection WHERE actor=? AND role=? AND expires>?",
            (actor, expected, now),
        ).fetchone()
        if not selected:
            return "请先查看提醒申请或管理员名单，再用对应编号确认。"
        text = ("批准申请 " if expected == "pending" else "撤销权限 ") + selected[0]
    op = re.fullmatch(r"(批准申请|同意申请|取消权限|撤销权限)\s*([0-9a-f]{8})", text)
    if op:
        if not owner:
            return "只有负责人能批准或撤销。"
        action, code = op.groups()
        if action in ("批准申请", "同意申请"):
            updated = db.execute(
                "UPDATE comfort_members SET role='manager' WHERE code=? AND role='pending'",
                (code,),
            )
        else:
            db.execute(
                "DELETE FROM comfort_proposals WHERE actor IN (SELECT actor FROM comfort_members WHERE code=?)",
                (code,),
            )
            updated = db.execute("DELETE FROM comfort_members WHERE code=?", (code,))
        return (
            ("已批准。" if action in ("批准申请", "同意申请") else "已撤销。")
            if updated.rowcount
            else "没有匹配这项操作的申请或授权。"
        )
    if text.startswith("确认提醒"):
        if not manager:
            return "你尚无修改提醒规则的权限。"
        code = text.removeprefix("确认提醒").strip()
        p = db.execute(
            "SELECT * FROM comfort_proposals WHERE actor=? AND code=?", (actor, code)
        ).fetchone()
        if not p or now >= p["expires"]:
            return "没有匹配的有效改动，请重新提出。"
        db.execute("DELETE FROM comfort_proposals WHERE actor=?", (actor,))
        changed = db.execute(
            "UPDATE comfort_policy SET low=?,high=?,minutes=?,version=version+1 WHERE area=? AND version=?",
            (p["low"], p["high"], p["minutes"], p["area"], p["version"]),
        )
        if not changed.rowcount:
            return "设置刚被更新，请查看后重新提出。"
        row = policy(db, p["area"])
        return "已生效：" + describe(
            row["area"], row["low"], row["high"], row["minutes"]
        )
    if not text.startswith(("查看", "查询", "看看", "目前", "现在")) and any(
        w in text for w in ("改", "调整", "设置", "设为", "设成")
    ):
        if not manager:
            return "你尚无修改权限，可以私聊说“申请管理舒适区提醒”。"
        return change(db, text, actor, now)
    last = db.execute(
        "SELECT status,receipt FROM resident_attempts ORDER BY attempted_ms DESC LIMIT 1"
    ).fetchone()
    last_text = (
        "还没有发过"
        if not last
        else (
            "上次发送成功，企微已回执"
            if last["status"] == "accepted" and last["receipt"]
            else (
                "上次企微回执显示发送失败"
                if last["status"] == "rejected"
                else "上次已尝试，结果未确认"
            )
        )
    )
    from ledger import run_info

    quiet = rules.in_local_window(now, (1380, 420))
    if db.execute("SELECT 1 FROM runs WHERE run_id='shadow'").fetchone():
        quiet = quiet or rules.in_local_window(now, run_info(db, "shadow")["quiet"])
    enabled = {"active": "已开启", "inactive": "未运行"}.get(
        timer_active, "定时器状态尚未确认"
    )
    return (
        f"居民群提醒{enabled}，现在{'处于' if quiet else '不在'}静默时段，{last_text}。"
        + "；".join(
            describe(r["area"], r["low"], r["high"], r["minutes"])
            for r in db.execute("SELECT * FROM comfort_policy ORDER BY area")
        )
    )


def handle(db, event, timer_active, now):
    if not all(
        isinstance(event.get(k), str) and event[k]
        for k in ("actor", "guid", "event", "text")
    ):
        raise ValueError("缺少已认证的会话身份")
    if event["text"].strip() == "申请绑定舒适区负责人":
        db.executescript(SCHEMA)
        with write(db):
            if db.execute("SELECT 1 FROM comfort_binding").fetchone():
                return "该提醒已有负责人。"
            grant = db.execute(
                "SELECT room FROM resident_grant WHERE id=1 AND guid=?",
                (event["guid"],),
            ).fetchone()
            if not grant:
                return "当前账号未绑定居民群提醒。"
            db.execute("DELETE FROM comfort_owner_requests WHERE expires<=?", (now,))
            prior = db.execute(
                "SELECT code FROM comfort_owner_requests WHERE guid=? AND room=? AND actor=?",
                (event["guid"], grant[0], event["actor"]),
            ).fetchone()
            code = prior[0] if prior else secrets.token_hex(8)
            if not prior:
                db.execute(
                    "INSERT INTO comfort_owner_requests VALUES(?,?,?,?,?)",
                    (
                        code,
                        event["guid"],
                        grant[0],
                        event["actor"],
                        now + 15 * rules.MINUTE,
                    ),
                )
            return f"本次身份核对编号 {code}，15分钟有效。请在原配置会话中核对；申请本身不授予权限。"
    with write(db):
        if not binding(db):
            pinned = configured_binding(db)
            if (
                pinned
                and pinned["guid"] == event["guid"]
                and not db.execute("SELECT 1 FROM resident_grant WHERE id=1").fetchone()
            ):
                return "居民群提醒已停用，当前没有群投递授权。"
            return "舒适区管理尚未绑定。"
        old = db.execute(
            "SELECT actor,result FROM comfort_actions WHERE guid=? AND event=?",
            (event["guid"], event["event"]),
        ).fetchone()
        if old:
            return (
                old["result"] if old["actor"] == event["actor"] else "会话来源不匹配。"
            )
        reply = process(db, event, timer_active, now)
        db.execute(
            "INSERT INTO comfort_actions VALUES(?,?,?,?,?,?)",
            (event["guid"], event["event"], event["actor"], event["text"], reply, now),
        )
        return reply


if __name__ == "__main__":
    import argparse
    import subprocess
    import sys

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=(
            "bind-owner",
            "bind-request",
            "private-chat",
            "admin-status",
            "send-invitation",
        ),
    )
    args = parser.parse_args()
    with closing(open_state()) as db:
        if args.action == "bind-owner":
            bind(db, sys.stdin.readline().strip())
        elif args.action == "bind-request":
            bind(db, request=sys.stdin.readline().strip())
        elif args.action in ("admin-status", "send-invitation"):
            import manual_invitation

            print(
                manual_invitation.handle(
                    db,
                    json.load(sys.stdin),
                    time.time_ns() // 1_000_000,
                    action=args.action,
                )
            )
        else:
            event = json.load(sys.stdin)
            try:
                timer = subprocess.run(
                    [
                        "systemctl",
                        "--user",
                        "is-active",
                        "qintopia-erhua-comfort-delivery.timer",
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=4,
                ).stdout.strip()
            except (OSError, subprocess.TimeoutExpired):
                timer = "unknown"
            print(handle(db, event, timer, time.time_ns() // 1_000_000))
