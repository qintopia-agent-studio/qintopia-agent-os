from __future__ import annotations

import json
import os
import re
import fcntl
import threading
import tempfile
from contextlib import contextmanager
from functools import wraps
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

from .parser import ActivityRecord, solitaire_thread_key, stable_activity_body
from .reminder_policy import ReminderPolicy
from .time_resolution import activity_time_signature


@dataclass
class ActivityUpsertResult:
    activity: ActivityRecord
    added_participants: List[str] = field(default_factory=list)
    removed_participants: List[str] = field(default_factory=list)
    previous: Dict[str, Any] = field(default_factory=dict)
    time_changed: bool = False


@dataclass
class ReminderJob:
    job_id: str
    activity_id: str
    reminder_type: str
    group_id: str
    due_at: str
    start_time: str
    source_message_ref: Dict[str, Any] = field(default_factory=dict)
    sent: bool = False
    status: str = "pending"
    send_result: Dict[str, Any] = field(default_factory=dict)


def locked(method):
    @wraps(method)
    def call(self, *args, **kwargs):
        with self._locked():
            return method(self, *args, **kwargs)
    return call


class ActivityRepository:
    def __init__(self, state_dir: str, reminder_policy: ReminderPolicy | None = None):
        self.state_dir = Path(state_dir).expanduser() if state_dir else None
        self.reminder_policy = reminder_policy or ReminderPolicy.from_env()
        self._mutex = threading.RLock()
        self._lock_depth = 0
        self._memory_activities: Dict[str, Dict[str, Any]] = {}
        self._memory_record_ids: Dict[str, str] = {}
        self._memory_reminders: Dict[str, Dict[str, Any]] = {}

    @locked
    def upsert_activity(self, activity: ActivityRecord) -> ActivityUpsertResult:
        activities = self._load_json("activities.json", default={})
        if not isinstance(activities, dict):
            activities = {}
        activity = self._merge_activity_identity(activity, activities)
        previous = activities.get(activity.activity_id, {}) if isinstance(activities, dict) else {}
        if isinstance(previous, dict) and previous.get("first_seen_at"):
            activity.first_seen_at = str(previous.get("first_seen_at") or activity.first_seen_at)
        if isinstance(previous, dict) and previous.get("solitaire_created_at"):
            activity.solitaire_created_at = str(previous.get("solitaire_created_at") or activity.solitaire_created_at)
        prior_seen = self._parse_iso_datetime(str(previous.get("last_seen_at") or ""))
        incoming_seen = self._parse_iso_datetime(activity.last_seen_at)
        body_changed = activity.stable_body_fingerprint != _body_fingerprint(previous)
        same_thread = bool(activity.solitaire_thread and activity.solitaire_thread == _thread_key(previous))
        # Arrival order does not break ties. A replay of the original body can
        # also collide with the retained ID after an edit, even with no author.
        if previous and ((prior_seen and incoming_seen and incoming_seen < prior_seen)
                         or (body_changed and (not same_thread or prior_seen == incoming_seen))):
            for key in activity.__dataclass_fields__:
                if key in previous:
                    setattr(activity, key, previous[key])
            return ActivityUpsertResult(activity=activity, previous=previous)
        # Compare after identity merging, time preservation and stale snapshot handling.
        # Only the transaction that changes the effective start may acknowledge it.
        time_changed = bool(
            previous and same_thread and body_changed
            and activity.time_resolution.get("state") == "resolved"
            and (activity.start_time != previous.get("start_time")
                 or (previous.get("time_resolution") or {}).get("state") == "needs_confirmation"
                 or (bool((previous.get("time_resolution") or {}).get("approximate"))
                     and not activity.time_resolution.get("approximate")))
        )
        old_names = set(previous.get("participant_names", [])) if isinstance(previous, dict) else set()
        new_names = set(activity.participant_names)
        if previous.get("start_time") == activity.start_time:
            activity.reminder_eligible_since = str(previous.get("reminder_eligible_since") or previous.get("first_seen_at") or activity.first_seen_at)
        else:
            activity.reminder_eligible_since = activity.last_seen_at or activity.first_seen_at
        reminders = self._load_json("reminders.json", default={})
        history = self._reminder_history(activity, activities, reminders)
        jobs = self._update_reminders(activity, reminders, history)
        activity.reminder_plan = self._plan(activity, jobs, reminders, history)
        activities[activity.activity_id] = activity.to_internal_fields()
        self._commit_activity_reminders(activities, reminders)
        return ActivityUpsertResult(
            activity=activity,
            added_participants=sorted(new_names - old_names),
            removed_participants=sorted(old_names - new_names),
            previous=previous if isinstance(previous, dict) else {},
            time_changed=time_changed,
        )

    def _merge_activity_identity(self, activity: ActivityRecord, activities: Dict[str, Any]) -> ActivityRecord:
        if not activity.source_group_id:
            return activity
        for activity_id, previous in activities.items():
            if not isinstance(previous, dict) or previous.get("source_group_id") != activity.source_group_id:
                continue
            prior_thread = _thread_key(previous)
            same_thread = bool(activity.solitaire_thread and activity.solitaire_thread == prior_thread)
            if activity.solitaire_thread and prior_thread and not same_thread:
                continue
            fingerprint = _body_fingerprint(previous)
            same_body = bool(fingerprint and fingerprint == activity.stable_body_fingerprint)
            preserve_time = same_body
            if same_thread and not same_body:
                old = _body(previous)
                new = stable_activity_body(activity.raw_solitaire_text)
                old_core, old_times = activity_time_signature(old)
                new_core, new_times = activity_time_signature(new)
                if not old_core or old_core != new_core:
                    # A labelled location edit can retain an otherwise identical agenda.
                    if not _same_except_location(old, new):
                        continue
                preserve_time = old_times == new_times
            if not same_thread and activity.activity_id != activity_id:
                # Older snapshots without thread evidence can still accept signups,
                # never a changed body on the strength of a model-written title.
                same_anchor = bool(activity.solitaire_created_at
                                   and activity.solitaire_created_at == previous.get("solitaire_created_at"))
                if not same_body or not (same_anchor or _same_planned_occurrence(activity.start_time, previous.get("start_time", ""))):
                    continue
            activity.activity_id = activity_id
            if preserve_time:
                # A reparse of unchanged text cannot move an already grounded start.
                prior_start = str(previous.get("start_time") or "")
                resolution = previous.get("time_resolution") or {}
                if (self._parse_start_time(prior_start) and _has_explicit_time(prior_start)
                        and resolution.get("state", "resolved") == "resolved"):
                    activity.start_time = prior_start
                    activity.time_resolution = dict(resolution)
                    activity.time_normalization_note = previous.get("time_normalization_note", "")
                activity.solitaire_thread = activity.solitaire_thread or prior_thread
            return activity
        if activity.activity_id in activities:
            # Identical body/start in two independently created threads.
            activity.activity_id = "act_" + _hash_compact(activity.activity_id + ":" + activity.solitaire_thread)
        return activity

    @locked
    def get_activity(self, activity_id: str) -> Dict[str, Any]:
        activities = self._load_json("activities.json", default={})
        if not isinstance(activities, dict):
            return {}
        activity = activities.get(activity_id, {})
        return dict(activity) if isinstance(activity, dict) else {}

    @locked
    def get_activity_for_feishu(self, activity_id: str) -> Dict[str, Any]:
        """Join the activity and its current plan under the same ledger lock."""
        activity = self.get_activity(activity_id)
        if not activity:
            return {}
        # These two optional columns never come from a model or an old snapshot.
        activity.pop("activity_reminder_at", None)
        activity.pop("activity_reminder_status", None)
        plan = activity.get("reminder_plan") or {}
        reminders = self._load_json("reminders.json", default={})
        ids = plan.get("job_ids", [])
        if not ids:
            if (plan.get("state") == "not_scheduled"
                    and plan.get("reason") in {"activity_started", "activity_inactive", "reminder_window_elapsed"}
                    and not any(job.get("activity_id") == activity_id for job in reminders.values())):
                activity["activity_reminder_status"] = "不适用"
            return activity
        if len(ids) != 1:
            return activity  # The occurrence table has a single reminder slot.
        job = reminders.get(ids[0]) or {}
        if (job.get("activity_id") != activity_id or job.get("start_time") != activity.get("start_time")
                or not job.get("due_at") or plan.get("due_at") != [job["due_at"]]):
            return activity
        activity["activity_reminder_at"] = job["due_at"]
        receipt = job.get("send_result") or {}
        if (job.get("status") == "pending" and job.get("sent") is False
                and not job.get("attempt_count") and not job.get("delivery_state") and not receipt):
            activity["activity_reminder_status"] = "未发送"
        elif (job.get("status") == "sent" and job.get("sent") is True
                and not job.get("delivery_state") and receipt.get("dry_run") is False
                and receipt.get("success") is True and receipt.get("confirmed_live") is True):
            activity["activity_reminder_status"] = "已发送"
        # Unknown delivery has no corresponding table option. Omit it; a previous
        # value may remain visible, but it is not evidence for replaying a send.
        return activity

    def record_message(self, activity: ActivityRecord, event: Any) -> None:
        self._append_jsonl(
            "messages.jsonl",
            {
                "activity_id": activity.activity_id,
                "event_id": getattr(event, "event_id", ""),
                "group_id": getattr(event, "group_id", ""),
                "sender_id": getattr(event, "sender_id", ""),
                "message_kind": getattr(event, "message_kind", ""),
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        )

    def record_parse_attempt(
        self,
        event: Any,
        *,
        handled: bool,
        reason: str,
        activity_id: str = "",
        diagnostic: Dict[str, Any] | None = None,
    ) -> None:
        payload = {
            "activity_id": activity_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "event_id": getattr(event, "event_id", ""),
            "group_id": getattr(event, "group_id", ""),
            "handled": bool(handled),
            "message_kind": getattr(event, "message_kind", ""),
            "reason": str(reason or ""),
        }
        if isinstance(diagnostic, dict):
            diagnostic_reason = str(diagnostic.get("reason") or "")
            if diagnostic_reason:
                payload["diagnostic_reason"] = diagnostic_reason
            for source_key, target_key in (
                ("response_preview", "diagnostic_preview"),
                ("error", "diagnostic_error"),
            ):
                value = str(diagnostic.get(source_key) or "")
                if value:
                    payload[target_key] = value
        self._append_jsonl("parse_attempts.jsonl", payload)

    def enqueue_feishu_sync(self, activity: ActivityRecord) -> None:
        self._append_jsonl(
            "feishu_sync_jobs.jsonl",
            {
                "activity_id": activity.activity_id,
                "source_message_id": activity.source_message_id,
                "status": "queued",
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        )

    def mark_feishu_sync_attempt(self, activity_id: str, result: Any) -> None:
        self._append_jsonl(
            "feishu_sync_jobs.jsonl",
            {
                "activity_id": activity_id,
                "status": "succeeded" if bool(getattr(result, "success", False)) else "failed",
                "mode": getattr(result, "mode", ""),
                "record_id": getattr(result, "record_id", ""),
                "error": getattr(result, "error", ""),
                "attempted_at": datetime.now(timezone.utc).isoformat(),
            },
        )

    def enqueue_feishu_retry(self, activity_id: str, source_message_id: str = "", error: str = "") -> None:
        self._append_jsonl(
            "feishu_retry.jsonl",
            {
                "activity_id": activity_id,
                "source_message_id": source_message_id,
                "error": error,
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        )

    def record_feishu_result(self, activity: ActivityRecord | str, result: Any) -> None:
        activity_id = activity.activity_id if isinstance(activity, ActivityRecord) else str(activity or "")
        self._append_jsonl(
            "feishu_writes.jsonl",
            {
                "activity_id": activity_id,
                "success": bool(getattr(result, "success", False)),
                "mode": getattr(result, "mode", ""),
                "skipped": bool(getattr(result, "skipped", False)),
                "record_id": getattr(result, "record_id", ""),
                "error": getattr(result, "error", ""),
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        )

    def get_feishu_record_id(self, activity_id: str) -> str:
        records = self._load_json("feishu_record_ids.json", default={})
        return str(records.get(activity_id, "") if isinstance(records, dict) else "")

    @locked
    def set_feishu_record_id(self, activity_id: str, record_id: str) -> None:
        if not activity_id or not record_id:
            return
        records = self._load_json("feishu_record_ids.json", default={})
        if not isinstance(records, dict):
            records = {}
        records[activity_id] = record_id
        self._save_json("feishu_record_ids.json", records)

    @locked
    def upsert_reminders(self, activity: ActivityRecord) -> List[Dict[str, Any]]:
        # Compatibility entrypoint: never update a plan independently of its activity.
        self.upsert_activity(activity)
        return self._build_reminder_jobs(activity)

    @staticmethod
    def _reminder_history(activity, activities, reminders):
        """Include split ledger rows only with positive thread, agenda and day evidence."""
        aliases = set()
        day = _planned_occurrence_key(activity.start_time)
        if activity.solitaire_thread and activity.source_group_id and day:
            body = stable_activity_body(activity.raw_solitaire_text)
            core, _ = activity_time_signature(body)
            for key, row in activities.items():
                if (key == activity.activity_id or not isinstance(row, dict)
                        or row.get("source_group_id") != activity.source_group_id
                        or _thread_key(row) != activity.solitaire_thread):
                    continue
                old_body = _body(row)
                if (core and core == activity_time_signature(old_body)[0]) or _same_except_location(old_body, body):
                    aliases.add(key)
        history = {}
        for key, job in reminders.items():
            if not isinstance(job, dict):
                continue
            if job.get("activity_id") == activity.activity_id or (
                    job.get("activity_id") in aliases and job.get("group_id") == activity.source_group_id
                    and _planned_occurrence_key(job.get("start_time")) == day):
                history[key] = job
        return history

    def _update_reminders(self, activity: ActivityRecord, reminders: Dict[str, Any], history) -> List[Dict[str, Any]]:
        jobs = self._build_reminder_jobs(activity)
        # New job IDs must not bypass uncertain sends. A confirmed delivery
        # consumes the offset for this solitaire occurrence only; independent
        # calendar edits retain their own delivery and diary projection.
        protected = set()
        for old in history.values():
            if self._reminder_status(old) == "pending_retry":
                self._terminalize(old, "ambiguous", "legacy_retry_needs_reconciliation")
            state = self._reminder_status(old)
            if (state in {"sending", "ambiguous"} or (state == "sent" and activity.solitaire_thread and
                    _same_planned_occurrence(activity.start_time, old.get("start_time", "")))):
                protected.add(old.get("reminder_type") or old.get("job_id", "").rsplit(":", 1)[-1])
        jobs = [job for job in jobs if job["reminder_type"] not in protected
                or self._reminder_status(reminders.get(job["job_id"], {})) in {"sent", "sending", "ambiguous"}]
        job_ids = {str(job.get("job_id") or "") for job in jobs}
        for existing_id, existing in history.items():
            if existing_id in job_ids or bool(existing.get("sent", False)):
                continue
            if self._reminder_status(existing) == "pending":
                self._terminalize(existing, "cancelled", "activity_changed")
        for job in jobs:
            existing = reminders.get(job["job_id"])
            if isinstance(existing, dict):
                if self._reminder_status(existing) == "cancelled" and not existing.get("attempt_count"):
                    reminders[job["job_id"]] = job
                    continue
                if not bool(existing.get("sent", False)) and self._reminder_status(existing) in {"pending"}:
                    existing.update(
                        {
                            "group_id": job["group_id"],
                            "due_at": job["due_at"],
                            "start_time": job["start_time"],
                            "activity_type": job["activity_type"],
                            "source_message_ref": dict(job.get("source_message_ref") or {}),
                        }
                    )
                    reminders[job["job_id"]] = existing
                continue
            reminders[job["job_id"]] = job
        return jobs

    @locked
    def due_reminders(self, now: datetime) -> List[ReminderJob]:
        now_utc = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
        reminders = self._load_json("reminders.json", default={})
        if not isinstance(reminders, dict):
            return []
        due: List[ReminderJob] = []
        changed = False
        for payload in reminders.values():
            if not isinstance(payload, dict):
                continue
            status = self._reminder_status(payload)
            if status == "sending" and self._reminder_sending_timed_out(payload, now_utc):
                self._terminalize(payload, "ambiguous", "send_outcome_unknown")
                changed = True
            if status == "pending_retry":
                self._terminalize(payload, "ambiguous", "legacy_retry_needs_reconciliation")
                changed = True
            if self._reminder_status(payload) != "pending":
                continue
            due_at = self._parse_iso_datetime(str(payload.get("due_at") or ""))
            if due_at is None or due_at > now_utc:
                continue
            activity = self.get_activity(str(payload.get("activity_id") or ""))
            if not activity:
                continue
            if str(activity.get("status") or "active") != "active":
                continue
            if str(activity.get("start_time") or "") != str(payload.get("start_time") or ""):
                continue
            start_at = self._parse_start_time(str(activity.get("start_time") or ""))
            if start_at is None or start_at <= now_utc:
                self._terminalize(payload, "expired", "activity_started")
                changed = True
                continue
            due.append(
                ReminderJob(
                    job_id=str(payload.get("job_id") or ""),
                    activity_id=str(payload.get("activity_id") or ""),
                    reminder_type=str(payload.get("reminder_type") or ""),
                    group_id=str(payload.get("group_id") or ""),
                    due_at=str(payload.get("due_at") or ""),
                    start_time=str(payload.get("start_time") or ""),
                    source_message_ref=dict(payload.get("source_message_ref") or {}) if isinstance(payload.get("source_message_ref"), dict) else {},
                    sent=bool(payload.get("sent", False)),
                    status=status,
                    send_result=dict(payload.get("send_result") or {}) if isinstance(payload.get("send_result"), dict) else {},
                )
            )
        if changed:
            self._save_reminder_outcomes(reminders)
        return due

    @locked
    def mark_reminder_sending(self, job_id: str, *, now: datetime | None = None) -> bool:
        if not job_id:
            return False
        reminders = self._load_json("reminders.json", default={})
        if not isinstance(reminders, dict):
            return False
        job = reminders.get(job_id)
        if not isinstance(job, dict):
            return False
        current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        status = self._reminder_status(job)
        if status != "pending":
            return False
        activity = self.get_activity(str(job.get("activity_id") or ""))
        if not activity or activity.get("status", "active") != "active" or activity.get("start_time") != job.get("start_time"):
            return False
        start = self._parse_start_time(str(job.get("start_time") or ""))
        due = self._parse_iso_datetime(str(job.get("due_at") or ""))
        if start is None or due is None or not due <= current < start:
            return False
        job["sent"] = False
        job["status"] = "sending"
        job["sending_at"] = current.isoformat()
        job["last_attempt_at"] = current.isoformat()
        job["attempt_count"] = int(job.get("attempt_count") or 0) + 1
        job.pop("error", None)
        job.pop("retryable", None)
        reminders[job_id] = job
        self._save_reminder_outcomes(reminders)
        return True

    @locked
    def mark_reminder_sent(self, job_id: str, result: Dict[str, Any]) -> str | None:
        if not job_id or result.get("success") is not True or result.get("dry_run") is not False:
            return
        reminders = self._load_json("reminders.json", default={})
        if not isinstance(reminders, dict):
            return
        job = reminders.get(job_id)
        if not isinstance(job, dict):
            return
        if self._reminder_status(job) not in {"sending", "ambiguous"}:
            return
        job["sent"] = True
        job["status"] = "sent"
        job.pop("delivery_state", None)
        job["sent_at"] = datetime.now(timezone.utc).isoformat()
        job["send_result"] = dict(result or {})
        reminders[job_id] = job
        self._save_reminder_outcomes(reminders)
        return job["activity_id"]

    @locked
    def mark_reminder_failed(self, job_id: str, result: Dict[str, Any]) -> None:
        if not job_id:
            return
        reminders = self._load_json("reminders.json", default={})
        if not isinstance(reminders, dict):
            return
        job = reminders.get(job_id)
        if not isinstance(job, dict):
            return
        if self._reminder_status(job) not in {"sending", "ambiguous"}:
            return
        # A failed/timeout response does not prove that the external send did not happen.
        retryable = False
        job["sent"] = False
        self._terminalize(job, "ambiguous", "send_outcome_unknown")
        job["last_attempt_at"] = datetime.now(timezone.utc).isoformat()
        job["error"] = str((result or {}).get("error") or "")
        job["retryable"] = retryable
        job["send_result"] = dict(result or {})
        reminders[job_id] = job
        self._save_reminder_outcomes(reminders)

    def record_reminder_attempt(self, job: ReminderJob, result: Dict[str, Any]) -> None:
        self._append_jsonl(
            "reminder_sends.jsonl",
            {
                "job_id": job.job_id,
                "activity_id": job.activity_id,
                "reminder_type": job.reminder_type,
                "group_id": job.group_id,
                "result": result,
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        )

    def _build_reminder_jobs(self, activity: ActivityRecord) -> List[Dict[str, Any]]:
        start_at = self._parse_start_time(activity.start_time)
        if (activity.status != "active" or not _has_explicit_time(activity.start_time)
                or (activity.time_resolution and activity.time_resolution.get("state") != "resolved")):
            return []
        if start_at is None:
            return []
        first_seen_at = None
        if _has_explicit_time(activity.start_time):
            first_seen_at = self._parse_iso_datetime(activity.reminder_eligible_since or activity.first_seen_at or activity.last_seen_at)
        jobs = []
        for offset in self.reminder_policy.offsets_for(activity.activity_type):
            due_at = start_at - offset.delta
            if first_seen_at is not None and due_at < first_seen_at:
                continue
            job_id = f"{activity.activity_id}:{_reminder_start_slug(activity.start_time)}:{offset.label}"
            jobs.append(
                {
                    "job_id": job_id,
                    "activity_id": activity.activity_id,
                    "reminder_type": offset.label,
                    "group_id": activity.source_group_id,
                    "due_at": due_at.astimezone(timezone.utc).isoformat(),
                    "start_time": activity.start_time,
                    "activity_type": activity.activity_type,
                    "source_message_ref": dict(activity.source_message_ref),
                    "sent": False,
                    "status": "pending",
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
            )
        return jobs

    def _parse_start_time(self, value: str) -> datetime | None:
        text = str(value or "").strip()
        if not text:
            return None
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(text, fmt)
                zone = ZoneInfo(os.getenv("QIWE_ACTIVITY_TIMEZONE", "Asia/Shanghai"))
                return parsed.replace(tzinfo=zone).astimezone(timezone.utc)
            except ValueError:
                continue
        return None

    @staticmethod
    def _terminalize(job: Dict[str, Any], state: str, reason: str) -> None:
        # Old releases skip failed/sent only. Retain a terminal legacy status so a
        # drained rollback cannot turn an uncertain or cancelled send into a retry.
        job.update(status="failed", delivery_state=state, reason=reason, retryable=False)

    def _reminder_status(self, job: Dict[str, Any]) -> str:
        if job.get("sent"):
            return "sent"
        if job.get("delivery_state"):
            return str(job["delivery_state"])
        status = str(job.get("status") or "").strip()
        if status:
            return status
        return "sent" if bool(job.get("sent", False)) else "pending"

    def _reminder_sending_timed_out(self, job: Dict[str, Any], now: datetime) -> bool:
        sending_at = self._parse_iso_datetime(str(job.get("sending_at") or ""))
        if sending_at is None:
            return True
        return now - sending_at >= timedelta(minutes=5)

    def _parse_iso_datetime(self, value: str) -> datetime | None:
        text = str(value or "").strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

    def _path(self, name: str) -> Path | None:
        if self.state_dir is None:
            return None
        return self.state_dir / "solitaire" / name

    def _load_json(self, name: str, *, default: Any) -> Any:
        path = self._path(name)
        if path is None:
            if name == "activities.json":
                return dict(self._memory_activities)
            if name == "feishu_record_ids.json":
                return dict(self._memory_record_ids)
            if name == "reminders.json":
                return dict(self._memory_reminders)
            return default
        try:
            if not path.exists():
                return default
            value = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(value, dict):
                raise ValueError("ledger must be an object")
            return value
        except (OSError, ValueError) as exc:
            raise RuntimeError("activity_ledger_unreadable") from exc

    def _save_json(self, name: str, value: Any) -> None:
        path = self._path(name)
        if path is None:
            if name == "activities.json":
                self._memory_activities = dict(value)
            elif name == "feishu_record_ids.json":
                self._memory_record_ids = dict(value)
            elif name == "reminders.json":
                self._memory_reminders = dict(value)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=".ledger-", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(value, handle, ensure_ascii=False, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, path)
            self._sync_directory(path.parent)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)

    @staticmethod
    def _sync_directory(path):
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    @contextmanager
    def _locked(self):
        with self._mutex:
            if self._lock_depth:
                yield
                return
            path = self._path(".activity.lock")
            if path is None:
                self._lock_depth += 1
                try:
                    yield
                finally:
                    self._lock_depth -= 1
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a") as handle:
                os.chmod(path, 0o600)
                fcntl.flock(handle, fcntl.LOCK_EX)
                self._lock_depth += 1
                try:
                    self._recover_transaction()
                    yield
                finally:
                    self._lock_depth -= 1
                    fcntl.flock(handle, fcntl.LOCK_UN)

    def _recover_transaction(self):
        pending = self._path("activity-transaction.json")
        if pending is None or not pending.exists():
            return
        transaction = self._load_json("activity-transaction.json", default={})
        if set(transaction) != {"activities", "reminders"} or any(not isinstance(v, dict) for v in transaction.values()):
            raise RuntimeError("activity_transaction_invalid")
        self._save_json("activities.json", transaction["activities"])
        self._save_json("reminders.json", transaction["reminders"])
        pending.unlink()
        self._sync_directory(pending.parent)

    def _commit_activity_reminders(self, activities, reminders):
        if self.state_dir is None:
            self._save_json("activities.json", activities)
            self._save_json("reminders.json", reminders)
            return
        self._save_json("activity-transaction.json", {"activities": activities, "reminders": reminders})
        self._recover_transaction()

    def _save_reminder_outcomes(self, reminders):
        activities = self._load_json("activities.json", default={})
        for activity in activities.values():
            plan = activity.get("reminder_plan") or {}
            ids = plan.get("job_ids") or []
            states = {self._reminder_status(reminders[j]) for j in ids if j in reminders}
            plan["pending_due_at"] = [reminders[j]["due_at"] for j in ids if j in reminders
                                      and self._reminder_status(reminders[j]) == "pending"]
            if not states:
                continue
            if "ambiguous" in states:
                plan.update(state="needs_reconciliation", reason="send_outcome_unknown")
            elif "sending" in states:
                plan.update(state="sending", reason="send_in_progress")
            elif "pending" in states:
                plan.update(state="scheduled", reason="scheduled")
            elif states == {"sent"}:
                plan.update(state="sent", reason="delivery_confirmed")
            else:
                plan.update(state="not_scheduled", reason="delivery_" + sorted(states)[0])
            activity["reminder_plan"] = plan
        self._commit_activity_reminders(activities, reminders)

    def _plan(self, activity, jobs, reminders, history):
        resolution = activity.time_resolution
        if activity.status != "active":
            return {"state": "not_scheduled", "reason": "activity_inactive", "due_at": []}
        if (resolution and resolution.get("state") != "resolved") or not _has_explicit_time(activity.start_time):
            return {"state": "needs_confirmation", "reason": resolution.get("reason", "missing_clock"), "due_at": []}
        start = self._parse_start_time(activity.start_time)
        seen = self._parse_iso_datetime(activity.last_seen_at)
        if start is None:
            return {"state": "needs_confirmation", "reason": "invalid_time", "due_at": []}
        if seen and start <= seen:
            return {"state": "not_scheduled", "reason": "activity_started", "due_at": []}
        if not jobs:
            if self._build_reminder_jobs(activity):
                # A future offset was suppressed by history, not a missed window.
                unknown = any(self._reminder_status(j) in {"ambiguous", "sending"}
                              for j in history.values())
                return {"state": "needs_reconciliation" if unknown else "not_scheduled",
                        "reason": "send_outcome_unknown" if unknown else "delivery_already_recorded",
                        "due_at": [], "pending_due_at": []}
            return {"state": "not_scheduled", "reason": "reminder_window_elapsed", "due_at": []}
        states = [self._reminder_status(reminders[j["job_id"]]) for j in jobs]
        if "ambiguous" in states or "sending" in states or "pending_retry" in states:
            return {"state": "needs_reconciliation", "reason": "send_outcome_unknown",
                    "pending_due_at": [j["due_at"] for j, status in zip(jobs, states) if status == "pending"],
                    "due_at": [j["due_at"] for j in jobs], "job_ids": [j["job_id"] for j in jobs]}
        state = "scheduled" if "pending" in states else "sent" if set(states) == {"sent"} else "not_scheduled"
        return {"state": state, "reason": "scheduled" if state == "scheduled" else "delivery_already_recorded",
                "pending_due_at": [j["due_at"] for j, status in zip(jobs, states) if status == "pending"],
                "due_at": [j["due_at"] for j in jobs], "job_ids": [j["job_id"] for j in jobs]}

    def _append_jsonl(self, name: str, value: Dict[str, Any]) -> None:
        path = self._path(name)
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n")


def _compact(value: str) -> str:
    return "".join(str(value or "").split()).lower()


def _hash_compact(value: str) -> str:
    import hashlib

    compact = _compact(value)
    if not compact:
        return ""
    return hashlib.sha256(compact.encode("utf-8")).hexdigest()[:20]


def _is_time_only(value: str) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            datetime.strptime(text, fmt)
            return True
        except ValueError:
            continue
    return False


def _same_planned_occurrence(current: str, previous: str) -> bool:
    current_key = _planned_occurrence_key(current)
    previous_key = _planned_occurrence_key(previous)
    if current_key and previous_key:
        return current_key == previous_key
    return True


def _body(previous):
    ref = previous.get("source_message_ref") or {}
    return stable_activity_body(previous.get("raw_solitaire_text") or (ref.get("msgData") or {}).get("title")
                                or previous.get("raw_summary") or "")


def _body_fingerprint(previous):
    return _hash_compact(_body(previous)) or previous.get("stable_body_fingerprint")


def _same_except_location(old, new):
    def without_place(body):
        return _compact(re.sub(r"(?:地点|地址|场地)\s*[:：]?[^，,；;。\n]+|[东南西北]门", "", body))
    return bool(without_place(old)) and without_place(old) == without_place(new)


def _thread_key(previous: Dict[str, Any]) -> str:
    return previous.get("solitaire_thread") or solitaire_thread_key(previous.get("source_message_ref"))


def _planned_occurrence_key(value: str) -> str:
    text = str(value or "").strip()
    if not text or _is_time_only(text):
        return ""
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return ""
    return parsed.strftime("%Y-%m-%d")


def _reminder_start_slug(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return "unscheduled"
    for fmt, output in (
        ("%Y-%m-%d %H:%M:%S", "%Y%m%dT%H%M%S"),
        ("%Y-%m-%d %H:%M", "%Y%m%dT%H%M"),
        ("%Y-%m-%d", "%Y%m%d"),
        ("%Y/%m/%d %H:%M:%S", "%Y%m%dT%H%M%S"),
        ("%Y/%m/%d %H:%M", "%Y%m%dT%H%M"),
        ("%Y/%m/%d", "%Y%m%d"),
    ):
        try:
            return datetime.strptime(text, fmt).strftime(output)
        except ValueError:
            continue
    compact = re.sub(r"[^0-9A-Za-z]+", "", text)
    return compact[:32] or "unscheduled"


def _has_explicit_time(value: str) -> bool:
    return bool(re.search(r"\d{1,2}:\d{2}", str(value or "")))
