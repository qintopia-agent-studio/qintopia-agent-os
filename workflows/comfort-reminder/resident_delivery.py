"""Deliver one fresh, locally reviewed invitation to Erhua's pinned resident group."""

import argparse
import http.client
import json
import os
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

import comfort_settings
import judge
import ledger
import rules
import source

PROFILE = Path.home() / ".hermes/profiles/erhua/.env"
STATE = Path.home() / ".local/state/qintopia-agentos/erhua-comfort/ledger.sqlite3"
ROOM_NAME = "秦托邦的小伙伴（新）"
QUIET = (23 * 60, 7 * 60)


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS resident_grant (
            id INTEGER PRIMARY KEY CHECK(id=1), room TEXT NOT NULL,
            guid TEXT NOT NULL, enabled_ms INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS resident_attempts (
            tick INTEGER PRIMARY KEY, area TEXT NOT NULL, attempted_ms INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'unconfirmed', receipt TEXT);
    """)


def profile():
    from dotenv import dotenv_values

    return dotenv_values(PROFILE, interpolate=False)


def verify_room(cfg):
    """Check the approved profile's configured home room by ID via the read-only API."""
    room, guid = cfg["QIWE_HOME_GROUP"], cfg["QIWE_GUID"]
    if not guid or not room or not re.fullmatch(r"[\w@.-]+", room):
        raise ValueError("缺少二花群或账号绑定")
    url = urlsplit(
        cfg.get("QIWE_API_URL") or "https://manager.qiweapi.com/qiwe/api/qw/doApi"
    )
    with closing(http.client.HTTPSConnection(url.hostname, timeout=10)) as client:
        req = {
            "method": "/room/batchGetRoomDetail",
            "params": {"guid": guid, "roomIdList": [room]},
        }
        client.request(
            "POST",
            url.path,
            json.dumps(req),
            {"content-type": "application/json", "x-qiwei-token": cfg["QIWE_TOKEN"]},
        )
        reply = client.getresponse()
        if reply.status != 200:
            raise ValueError("企微群身份查询失败")
        body = json.load(reply)
    rooms = (body.get("data") or {}).get("roomList", [])
    if body.get("code") not in (0, 200) or not any(
        str(row.get("roomId")) == room and row.get("roomName") == ROOM_NAME
        for row in rooms
    ):
        raise ValueError("二花绑定群与负责人确认的企微群不一致")
    return room, guid


def enable(db, cfg):
    room, guid = verify_room(cfg)
    with ledger.transaction(db):
        old = db.execute("SELECT room,guid FROM resident_grant").fetchone()
        if old and tuple(old) != (room, guid):
            raise ValueError("已有其他绑定")
        db.execute(
            "INSERT OR IGNORE INTO resident_grant VALUES (1,?,?,?)",
            (room, guid, source.now_ms()),
        )


class DeliveryRejected(ValueError):
    """The provider explicitly reported that this send failed."""


def send(room, draft):
    result = subprocess.run(
        [
            "/usr/local/bin/hermes",
            "-p",
            "erhua",
            "send",
            "--json",
            "--to",
            "qiwe:" + room,
            "--file",
            "-",
        ],
        input=draft,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=25,
        check=False,
    )
    reply = json.loads(result.stdout)
    if not isinstance(reply, dict):
        return None
    raw = reply.get("raw_response")
    if not isinstance(raw, dict):
        return None
    data = raw.get("data")
    if isinstance(data, dict) and data.get("isSendSuccess") == 0:
        raise DeliveryRejected()
    if result.returncode or reply.get("success") is not True or raw.get("code") != 0:
        return None
    if isinstance(data, dict) and data.get("isSendSuccess") == 1:
        message_id = data.get("msgServerId")
        if type(message_id) in (int, str) and re.fullmatch(
            r"[1-9][0-9]*", str(message_id)
        ):
            return str(message_id)
    return None


def deliver(db, cfg, transport=send, clock=source.now_ms):
    with ledger.transaction(db):
        now = clock()
        tick = now - now % rules.BATCH
        grant = db.execute("SELECT * FROM resident_grant WHERE id=1").fetchone()
        if (
            not grant
            or tick <= grant["enabled_ms"]
            or rules.in_local_window(now, QUIET)
        ):
            return "idle"
        if (grant["room"], grant["guid"]) != (
            cfg.get("QIWE_HOME_GROUP"),
            cfg.get("QIWE_GUID"),
        ):
            raise ValueError("二花的账号或群绑定有变")
        if db.execute(
            "SELECT 1 FROM resident_attempts WHERE tick=?", (tick,)
        ).fetchone():
            return "already-attempted"
        reviews = ledger.comparisons(db, "shadow", tick)
        if not reviews or reviews[0]["status"] != "decided":
            return "idle"
        info = ledger.run_info(db, "shadow")
        decision = reviews[0]["decision"]
        if (
            info["mode"] != "shadow"
            or info["judge_source"] != "model"
            or not decision
            or decision["choice"] != "值得招呼"
        ):
            return "idle"
        area = decision["area"]
        candidate = reviews[0]["context"]["candidates"][area]
        reported = candidate["reported_ms"]
        if (
            not grant["enabled_ms"] < reported <= tick
            or not rules.reading_is_fresh(reported, now)
            or rules.in_local_window(now, info["quiet"])
        ):
            return "idle"
        draft = decision["draft"]
        if not draft.strip() or re.search(
            r"MEDIA\s*:|@|<|>|[\x00-\x1f]", draft, re.IGNORECASE
        ):
            return "unsafe-text"
        # A still-fresh draft may have been written by the previous release.
        try:
            judge.validate_comparison(reviews[0]["context"], decision)
        except ValueError:
            return "unsafe-text"
        last = db.execute(
            "SELECT MAX(attempted_ms) FROM resident_attempts WHERE area=?", (area,)
        ).fetchone()[0]
        interval = rules.HOUR
        if comfort_settings.configured_binding(db) or candidate.get("cycle"):
            if not comfort_settings.binding(db):
                return "settings-changed"
            active = comfort_settings.cycle(db, area, tick)
            if candidate.get("cycle") != active:
                return "settings-changed"
            interval = active["minutes"] * rules.MINUTE
            if (
                active["last"] is not None
                and not active["low"] <= candidate["temperature"] <= active["high"]
            ):
                return "outside-range"
        if last is not None and now - last < interval:
            return "cooldown"
        db.execute(
            "INSERT INTO resident_attempts(tick,area,attempted_ms) VALUES (?,?,?)",
            (tick, area, now),
        )
    # Reservation survives a timeout, lost acknowledgement, process crash or restart.
    try:
        receipt = transport(grant["room"], draft)
    except (ValueError, OSError, subprocess.SubprocessError):
        receipt = None
    if not receipt:
        return "unconfirmed"
    with ledger.transaction(db):
        db.execute(
            "UPDATE resident_attempts SET status='accepted',receipt=? WHERE tick=? AND status='unconfirmed'",
            (receipt, tick),
        )
    return "accepted"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("enable", "disable", "run", "status"))
    action = parser.parse_args().action
    os.umask(0o077)
    if not STATE.is_file():
        raise ValueError("缺少既有二花试判账本")
    with closing(sqlite3.connect(STATE, isolation_level=None, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        initialize(db)
        if action == "enable":
            enable(db, profile())
        elif action == "disable":
            db.execute("DELETE FROM resident_grant WHERE id=1")
        elif action == "run":
            return deliver(db, profile())
        grant = db.execute("SELECT enabled_ms FROM resident_grant").fetchone()
        return {
            "enabled_ms": grant[0] if grant else None,
            "attempts": [
                dict(row)
                for row in db.execute(
                    "SELECT tick,area,attempted_ms,status,receipt FROM resident_attempts ORDER BY tick DESC LIMIT 5"
                )
            ],
        }


if __name__ == "__main__":
    try:
        result = main()
        print(json.dumps(result, ensure_ascii=False))
        sys.exit(int(result == "unconfirmed"))
    except Exception as error:  # noqa: BLE001 - keep private profile and transport details out of service logs.
        print("居民群提醒执行失败", type(error).__name__, file=sys.stderr)
        sys.exit(1)
