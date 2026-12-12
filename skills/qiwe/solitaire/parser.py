from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from .time_resolution import resolve_time


@dataclass
class ActivityRecord:
    activity_id: str
    source_group_id: str
    source_message_id: str
    source_sender_id: str
    activity_subject: str
    source_message_ref: Dict[str, Any] = field(default_factory=dict)
    activity_identity: str = ""
    stable_body_fingerprint: str = ""
    activity_type: str = ""
    activity_detail: str = ""
    start_time: str = ""
    solitaire_created_at: str = ""
    time_normalization_note: str = ""
    time_resolution: Dict[str, Any] = field(default_factory=dict)
    reminder_plan: Dict[str, Any] = field(default_factory=dict)
    reminder_eligible_since: str = ""
    participant_names: List[str] = field(default_factory=list)
    participant_count: int = 0
    promo_text: str = ""
    status: str = "active"
    raw_summary: str = ""
    first_seen_at: str = ""
    last_seen_at: str = ""
    activity_location: str = ""
    raw_solitaire_text: str = ""
    solitaire_thread: str = ""
    reply_body: str = ""  # Transient; never projected into the ledger or diary.

    def to_internal_fields(self) -> Dict[str, Any]:
        return {
            "activity_id": self.activity_id,
            "source_group_id": self.source_group_id,
            "source_message_id": self.source_message_id,
            "source_sender_id": self.source_sender_id,
            "source_message_ref": dict(self.source_message_ref),
            "activity_subject": self.activity_subject,
            "activity_identity": self.activity_identity,
            "stable_body_fingerprint": self.stable_body_fingerprint,
            "activity_type": self.activity_type,
            "activity_detail": self.activity_detail,
            "activity_location": self.activity_location,
            "start_time": self.start_time,
            "solitaire_created_at": self.solitaire_created_at,
            "solitaire_thread": self.solitaire_thread,
            "time_normalization_note": self.time_normalization_note,
            "time_resolution": dict(self.time_resolution),
            "reminder_plan": dict(self.reminder_plan),
            "reminder_eligible_since": self.reminder_eligible_since,
            "participant_names": list(self.participant_names),
            "participant_count": self.participant_count,
            "promo_text": self.promo_text,
            "status": self.status,
            "raw_summary": self.raw_summary,
            "raw_solitaire_text": self.raw_solitaire_text,
            "first_seen_at": self.first_seen_at,
            "last_seen_at": self.last_seen_at,
        }


def _text(value: Any) -> str:
    return str(value if value is not None else "").replace("\r\n", "\n").strip()


def _compact(value: str) -> str:
    return "".join(_text(value).split()).lower()


def _hash(value: str, length: int = 16) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:length]


def strip_locale_header(title: str) -> str:
    lines = _text(title).splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and lines[0].lstrip().startswith("#"):
        lines.pop(0)
    return "\n".join(lines).strip()


def stable_activity_body(title: str) -> str:
    return "\n".join(_activity_lines(title)).strip()


_ROSTER_START = re.compile(r"^\s*(?:[1１][.．、)）](?!\d)|[（(][1１][）)]|①)\s*\S")
_ROSTER_LABEL = re.compile(r"^\s*(?:报名名单|参与人名单|接龙名单|参加人员|参与人|报名|名单)\s*(?:[:：]|$)")


def _activity_lines(title: str) -> list[str]:
    lines = strip_locale_header(title).splitlines()
    # A numbered agenda may precede the signup list, which restarts at 1.
    # Exclude the entire roster, including multiline notes on a signup.
    for i, line in enumerate(lines):
        if _ROSTER_LABEL.match(line):
            lines = lines[:i]
            break
    else:
        for i in range(len(lines) - 1, -1, -1):
            if _ROSTER_START.match(lines[i]):
                lines = lines[:i]
                break
    return lines


def _grounded_location(title: str, candidate: str) -> str:
    if not isinstance(candidate, str) or not candidate.strip():
        return ""
    location = candidate.strip()
    return location if any(location in line for line in _activity_lines(title)) else ""


_PRIVATE_OR_ACTION = re.compile(
    r"[\r\n@＠]|名单|参与人|报名|提醒|通知|闹钟|已安排|已记|记录|登记|写入|录入|同步|成功|飞书|日记本|日历|发送|定时|完成|承诺|\d+\s*人"
)
_CONNECTORS = re.compile(r"二花看到|大家|小伙伴们|一起来?|欢迎|来啦|先吃|再玩|然后|接着|先|再|吧|啦|哦|呀|呢|[，。,！!～、；：:「」\s]")


def safe_reply_fragment(value: str, activity: ActivityRecord, *, grounded: bool = True) -> str:
    """Allow short source phrases and conversational glue, not arbitrary model claims."""
    if not value or len(value) > 120 or _PRIVATE_OR_ACTION.search(value):
        return ""
    compact = _compact(value)
    if _PRIVATE_OR_ACTION.search(compact) or any(_compact(name) in compact for name in activity.participant_names if name):
        return ""
    if grounded:
        source = _compact(stable_activity_body(activity.raw_solitaire_text))
        # A clock must remain in its verbatim clause, with its stage and qualifiers.
        if re.search(r"\d[:：.．]\d|[\d零一二两三四五六七八九十]点", compact):
            clause = compact.strip("，。！!～、；「」")
            if not re.search(r"(?:^|[，,。；;！!])" + re.escape(clause) + r"(?:$|[，,。；;！!]|一起)", source):
                return ""
        phrases = [part for part in _CONNECTORS.split(compact) if part]
        if not phrases:
            return ""
        cursor = 0
        for part in phrases:
            index = source.find(part, cursor)
            if index < 0:
                return ""
            cursor = index + len(part)
    return value.strip()


def _activity_id(group_id: str, stable_fingerprint: str, start_time: str, title: str, subject: str) -> str:
    if stable_fingerprint:
        key = f"{group_id}|body:{stable_fingerprint}|{_compact(start_time)}"
    elif start_time:
        key = f"{group_id}|subject:{_compact(subject)}|{_compact(start_time)}"
    else:
        key = f"{group_id}|subject:{_compact(subject)}|{_hash(strip_locale_header(title))}"
    return "act_" + _hash(key, 20)


def _promo_text(subject: str, detail: str, start_time: str, count: int) -> str:
    subject = subject or "这场活动"
    parts = [f"一起参加「{subject}」"]
    if start_time:
        parts.append(f"时间：{start_time}")
    if detail:
        parts.append(f"地点/详情：{detail}")
    parts.append(f"当前已有 {count} 人接龙")
    return "，".join(parts) + "。"


async def parse_activity_record(event: Any, content_parser: Any | None = None) -> Optional[ActivityRecord]:
    if _text(getattr(event, "message_kind", "")) != "solitaire":
        return None
    if content_parser is None:
        return None
    return await content_parser.parse(event)


def build_activity_record_from_fields(
    event: Any,
    title: str,
    *,
    activity_subject: str,
    activity_type: str = "",
    activity_identity: str = "",
    activity_detail: str = "",
    activity_location: str = "",
    start_time: str = "",
    participant_names: List[str] | None = None,
    promo_text: str = "",
    time_facts: Dict[str, Any] | None = None,
    reply_body: str = "",
) -> Optional[ActivityRecord]:
    subject = _text(activity_subject)
    participants = [_text(name) for name in (participant_names or []) if _text(name)]
    if not subject or not participants:
        return None
    seen_at = getattr(event, "timestamp", None)
    if isinstance(seen_at, datetime):
        last_seen_at = seen_at.astimezone(timezone.utc).isoformat()
    else:
        last_seen_at = datetime.now(timezone.utc).isoformat()
    # Wall-clock observation time may timestamp the record, but is not evidence of
    # when a timestamp-less solitaire was created.
    solitaire_created_at = solitaire_created_at_from_event(event)
    detail = _text(activity_detail)
    anchor = datetime.fromisoformat(solitaire_created_at) if solitaire_created_at else None
    resolution = resolve_time(start_time, anchor=anchor, timezone=str(_activity_timezone()),
                              source=stable_activity_body(title), facts=time_facts)
    normalized_start_time = resolution.start_time or _text(start_time)
    time_normalization_note = "" if resolution.state == "resolved" else "活动日期或时刻还不明确，暂未安排开始前提醒；请在接龙里补充完整日期和时间。"
    if resolution.reason == "resolved_from_creation_day":
        time_normalization_note = f"接龙未写日期，已按首次发起当天（{resolution.start_time[:10]}）记录。"
    stable_body = stable_activity_body(title)
    stable_body_fingerprint = _hash(_compact(stable_body), 20) if stable_body else ""
    identity = _text(activity_identity) or _first_nonempty_line(stable_body) or subject
    activity_id = _activity_id(_text(getattr(event, "group_id", "")), stable_body_fingerprint, normalized_start_time, title, subject)
    raw_summary = "\n".join(strip_locale_header(title).splitlines()[:12])
    sender_display = _text(getattr(event, "sender_name", "")) or (participants[0] if participants else "") or _text(getattr(event, "sender_id", ""))
    source_message_ref = build_source_message_ref(event)
    return ActivityRecord(
        activity_id=activity_id,
        source_group_id=_text(getattr(event, "group_id", "")),
        source_message_id=_text(getattr(event, "event_id", "")),
        source_sender_id=sender_display,
        source_message_ref=source_message_ref,
        solitaire_thread=solitaire_thread_key(getattr(event, "raw_event_ref", {})),
        reply_body=reply_body if isinstance(reply_body, str) else "",
        activity_subject=subject,
        activity_identity=identity,
        stable_body_fingerprint=stable_body_fingerprint,
        activity_type=_text(activity_type),
        activity_detail=detail,
        activity_location=_grounded_location(title, activity_location),
        start_time=normalized_start_time,
        solitaire_created_at=solitaire_created_at,
        time_normalization_note=time_normalization_note,
        time_resolution=resolution.to_dict(),
        participant_names=participants,
        participant_count=len(participants),
        promo_text=_text(promo_text) or _promo_text(subject, detail, normalized_start_time, len(participants)),
        raw_summary=raw_summary,
        raw_solitaire_text=title,
        first_seen_at=last_seen_at,
        last_seen_at=last_seen_at,
    )


def solitaire_thread_key(raw: Any) -> str:
    # A sender, forwarding timestamp or model-written title is not thread evidence.
    data = raw.get("msgData") if isinstance(raw, dict) else None
    info = data.get("solitaireInfo") if isinstance(data, dict) else None
    if not isinstance(info, dict) or not _text(info.get("authorId")):
        return ""
    # A signup's timestamp may anchor legacy date resolution but cannot identify a thread.
    created = next((stamp for key in ("createTime", "createdAt", "timestamp")
                    if (stamp := _epoch_datetime(info.get(key)))), None)
    return _hash(f"{_text(info['authorId'])}|{created.isoformat()}", 24) if created else ""


def solitaire_created_at_from_event(event: Any, *, fallback: str = "") -> str:
    raw_event = getattr(event, "raw_event_ref", {})
    candidates: List[datetime] = []
    if isinstance(raw_event, dict):
        msg_data = raw_event.get("msgData") if isinstance(raw_event.get("msgData"), dict) else {}
        solitaire_info = msg_data.get("solitaireInfo") if isinstance(msg_data.get("solitaireInfo"), dict) else {}
        for item in solitaire_info.get("items", []) if isinstance(solitaire_info.get("items"), list) else []:
            if not isinstance(item, dict):
                continue
            parsed = _epoch_datetime(item.get("timestamp"))
            if parsed is not None:
                candidates.append(parsed)
        for key in ("timestamp", "createTime", "createdAt"):
            parsed = _epoch_datetime(solitaire_info.get(key))
            if parsed is not None:
                candidates.append(parsed)
        parsed = _epoch_datetime(raw_event.get("timestamp"))
        if parsed is not None:
            candidates.append(parsed)

    sent_at = getattr(event, "timestamp", None)
    if isinstance(sent_at, datetime):
        candidates.append(sent_at.astimezone(timezone.utc))
    if candidates:
        return min(candidates).isoformat()
    return fallback


def _epoch_datetime(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        timestamp = float(value)
    except (TypeError, ValueError):
        return None
    if isinstance(value, bool) or timestamp <= 0:
        return None
    if timestamp > 10_000_000_000:
        timestamp = timestamp / 1000
    try:
        return datetime.fromtimestamp(timestamp, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def normalize_start_time_from_event(start_time: Any, event: Any) -> tuple[str, str]:
    created = solitaire_created_at_from_event(event)
    anchor = datetime.fromisoformat(created) if created else getattr(event, "timestamp", None)
    result = resolve_time(start_time, anchor=anchor, timezone=str(_activity_timezone()))
    note = "已按接龙首次发起时间确认活动时间。" if result.state == "resolved" and result.start_time != _text(start_time) else ""
    if result.state != "resolved":
        note = "时间待确认，暂未安排提醒。"
    return result.start_time or _text(start_time), note


def _activity_timezone() -> ZoneInfo:
    try:
        import os

        return ZoneInfo(os.getenv("QIWE_ACTIVITY_TIMEZONE", "Asia/Shanghai"))
    except Exception:
        return ZoneInfo("Asia/Shanghai")


def _first_nonempty_line(value: str) -> str:
    for line in _text(value).splitlines():
        if line.strip():
            return line.strip()
    return ""


def build_source_message_ref(event: Any) -> Dict[str, Any]:
    raw_event = getattr(event, "raw_event_ref", {})
    if not isinstance(raw_event, dict):
        return {}
    msg_data = raw_event.get("msgData") if isinstance(raw_event.get("msgData"), dict) else {}
    msg_server_id = _text(raw_event.get("msgServerId"))
    if not msg_server_id or not msg_data:
        return {}
    ref = {
        "msgServerId": msg_server_id,
        "msgUniqueIdentifier": _text(raw_event.get("msgUniqueIdentifier")),
        "userId": _text(raw_event.get("senderId")),
        "showName": _text(getattr(event, "sender_name", "")),
        "timeStamp": raw_event.get("timestamp"),
        "msgType": raw_event.get("msgType"),
        "newMsgType": _text(raw_event.get("newMsgType")),
        "msgData": msg_data,
    }
    solitaire_info = msg_data.get("solitaireInfo") if isinstance(msg_data.get("solitaireInfo"), dict) else {}
    if solitaire_info:
        ref["solitaireAuthorId"] = _text(solitaire_info.get("authorId"))
    return {key: value for key, value in ref.items() if value not in ("", None)}


def summarize_activity_for_agent(activity: ActivityRecord) -> str:
    names = "、".join(activity.participant_names) if activity.participant_names else "暂无"
    return (
        "用户发送了一条群接龙消息。\n\n"
        f"活动主题：{activity.activity_subject}\n"
        f"活动类型：{activity.activity_type or '未分类'}\n"
        f"活动详情：{activity.activity_detail or '未提供'}\n"
        f"开始时间：{activity.start_time or '未识别'}\n"
        f"当前参与人数：{activity.participant_count}\n"
        f"参与人：{names}\n"
        f"宣传语草稿：{activity.promo_text}"
    )
