"""QiWe text wire contract. No I/O, authorization or retry policy."""

from __future__ import annotations

import json
from typing import Any

if __package__:
    from .nats_capture import parse_strict_bounded_json
else:
    from nats_capture import parse_strict_bounded_json


TEXT_METHODS = ("/msg/sendText", "/msg/sendHyperText")
MAX_RESPONSE_BYTES = 65_536


class InvalidTextRequest(ValueError):
    """Request validation failed before transport."""


def _validate_identifier(value: Any) -> None:
    if (not isinstance(value, str) or not value or value != value.strip()
            or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value)):
        raise InvalidTextRequest("invalid QiWe identifier")
    try:
        value.encode("utf-8")
    except UnicodeError as exc:
        raise InvalidTextRequest("invalid QiWe identifier") from exc


def validate_text_account(guid: str) -> None:
    if guid != "":
        _validate_identifier(guid)


def build_text_request(
    guid: str,
    target: str,
    text: str,
    *,
    group: bool,
    no_need_read: bool = False,
    mentions: tuple[str, ...] = (),
    reply: dict | None = None,
) -> dict:
    """Serialize exactly the caller-approved text, including deliberate whitespace."""
    if not isinstance(group, bool) or not isinstance(no_need_read, bool):
        raise InvalidTextRequest("invalid QiWe text flags")
    if not isinstance(text, str) or isinstance(mentions, (str, bytes)) or not isinstance(mentions, (list, tuple)):
        raise InvalidTextRequest("invalid QiWe text or mentions")
    if reply is not None and not isinstance(reply, dict):
        raise InvalidTextRequest("invalid QiWe reply")
    validate_text_account(guid)
    for value in (target, *mentions):
        _validate_identifier(value)
    if any(c not in "\n\t" and (ord(c) < 32 or 127 <= ord(c) <= 159) for c in text):
        raise InvalidTextRequest("invalid QiWe text")
    if not text.strip() or (not group and (mentions or reply is not None)):
        raise InvalidTextRequest("invalid QiWe text request")
    params: dict[str, Any] = {"toId": target, "isNoNeedRead": no_need_read, "content": text}
    if guid:
        params["guid"] = guid
    if group:
        segments = [{"subtype": 1, "text": user_id} for user_id in mentions]
        segments.append({"subtype": 0, "text": text})
        params["content"] = segments
    # Numbers and strings can collapse to the same JSON key. Snapshot only the
    # quote, so a quote never changes the validation limits of the approved text.
    try:
        text.encode("utf-8")
        if reply is not None:
            encoded = json.dumps(reply, ensure_ascii=False, allow_nan=False).encode("utf-8")
            snapshot = json.loads(encoded)
            if snapshot != reply:
                raise ValueError("lossy QiWe quote")
            params["reply"] = snapshot
    except (ValueError, TypeError, RecursionError) as exc:
        raise InvalidTextRequest("invalid QiWe wire payload") from exc
    return {"method": TEXT_METHODS[1 if group else 0], "params": params}


def _identifier(value: Any) -> str | None:
    if type(value) is int and 0 <= value < 2**64:
        return str(value)
    if isinstance(value, str) and value:
        return value
    return None


def _consistent(row: dict, guid: str, target: str) -> bool:
    for key, expected in (("code", 0), ("errorCode", 0), ("errcode", 0), ("isSendSuccess", 1)):
        if key in row and (type(row[key]) is not int or row[key] != expected):
            return False
    if "guid" in row and (not guid or row["guid"] != guid):
        return False
    if any(key in row and row[key] is not False for key in ("dryRun", "skipped", "duplicate")):
        return False
    if "success" in row and row["success"] is not True:
        return False
    return all(
        _identifier(row[key]) == target
        for key in ("toId", "chatId", "chat_id", "roomId", "room_id", "to_id")
        if key in row
    )


def _confirmed_text_result(envelope: Any, guid: str, target: str) -> dict | None:
    """Return minimal, normalized evidence from a decoded 2xx body, or None for unknown."""
    if not target.strip() or not isinstance(envelope, dict) or "code" not in envelope:
        return None
    item = envelope.get("data")
    if isinstance(item, list) and len(item) == 1:
        item = item[0]
    if not isinstance(item, dict) or "isSendSuccess" not in item:
        return None
    if not all(_consistent(row, guid, target) for row in (envelope, item)):
        return None
    result: dict[str, Any] = {"isSendSuccess": 1}
    for row in (item, envelope):
        if "msgServerId" in row:
            value = _identifier(row["msgServerId"])
            if not (value and value.isascii() and value.isdigit() and not value.startswith("0")
                    and len(value) <= 20 and int(value) < 2**64):
                return None
            if result.setdefault("msgServerId", value) != value:
                return None
        if "msgUniqueIdentifier" in row:
            value = row["msgUniqueIdentifier"]
            if not (isinstance(value, str) and 0 < len(value) <= 240
                    and value.isascii() and value.isprintable() and " " not in value):
                return None
            if result.setdefault("msgUniqueIdentifier", value) != value:
                return None
    return result


def _parse_integer(literal: str) -> int | float:
    # Preserve negative zero as a non-integer. Match serde_json's finite fallback.
    return float(literal) if literal == "-0" or len(literal) > 20 else int(literal)


def parse_text_response(status: int, raw: bytes, guid: str, target: str) -> dict | None:
    if (type(status) is not int or not 200 <= status < 300 or not isinstance(raw, bytes)
            or not isinstance(target, str) or not isinstance(guid, str)):
        return None
    try:
        envelope = parse_strict_bounded_json(
            raw, max_bytes=MAX_RESPONSE_BYTES, max_depth=32, max_nodes=5_000,
            max_string_bytes=16_384, max_key_bytes=256,
            parse_int=_parse_integer,
        )
    except (ValueError, RecursionError):
        return None
    return _confirmed_text_result(envelope, guid, target)


def adapter_receipt(result: Any, target: str, guid: str = "") -> dict | None:
    """Read a trusted adapter's normalized SendResult. Wire bytes go to parse_text_response."""
    if (getattr(result, "success", None) is not True or getattr(result, "error", None)
            or getattr(result, "dry_run", False) is not False):
        return None
    return _confirmed_text_result(getattr(result, "raw_response", None), guid, target)


def unsubmitted_execution(result: Any) -> str | None:
    """Only the adapter's explicit local markers can release an attempt reservation."""
    raw = getattr(result, "raw_response", None)
    if not isinstance(raw, dict):
        return None
    if set(raw) == {"dryRun"} and raw["dryRun"] is True:
        return "simulated"
    if set(raw) == {"skipped"} and raw["skipped"]:
        return "skipped"
    if raw == {"outcome": "not_submitted"} and getattr(result, "success", None) is False:
        return "blocked"
    return None



def confirmed_cli_server_id(stdout: bytes | bytearray | str, target: str, profile: str) -> str | None:
    """The two fixed-group Hermes jobs require the server receipt in addition to acceptance."""
    if isinstance(stdout, bytearray):
        stdout = bytes(stdout)
    try:
        reply = parse_strict_bounded_json(
            stdout, max_bytes=MAX_RESPONSE_BYTES, max_depth=32, max_nodes=5_000,
            max_string_bytes=16_384, max_key_bytes=256, parse_int=_parse_integer,
        )
    except (ValueError, RecursionError):
        return None
    if not isinstance(reply, dict) or reply.get("success") is not True:
        return None
    raw = reply.get("raw_response")
    if not isinstance(raw, dict) or not _consistent(reply, "", target):
        return None
    item = raw.get("data")
    if isinstance(item, list) and len(item) == 1:
        item = item[0]
    if not isinstance(item, dict):
        return None
    for row in (reply, raw, item):
        expected = {"platform": "qiwe", "profile": profile, "target": f"qiwe:{target}"}
        if any(key in row and row[key] != value for key, value in expected.items()):
            return None
    # The CLI has no independent account evidence. A returned guid is unverifiable here.
    data = _confirmed_text_result(raw, "", target)
    if data is None or not data.get("msgServerId"):
        return None
    if "msgServerId" in reply and _identifier(reply["msgServerId"]) != data["msgServerId"]:
        return None
    if reply.get("message_id") is not None and _identifier(reply["message_id"]) != data["msgServerId"]:
        return None
    if "msgUniqueIdentifier" in reply and (
            "msgUniqueIdentifier" not in data or reply["msgUniqueIdentifier"] != data["msgUniqueIdentifier"]):
        return None
    return data["msgServerId"]
