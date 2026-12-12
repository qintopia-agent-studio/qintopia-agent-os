from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from .activity_service import ActivityService

logger = logging.getLogger(__name__)


@dataclass
class SolitaireProcessResult:
    handled: bool
    activity_id: str = ""
    is_new_activity: bool = False
    time_changed: bool = False
    approximate: bool = False
    reply_body: str = ""
    quoted_time: str = ""
    participant_count: int = 0
    activity_subject: str = ""
    start_time: str = ""
    time_normalization_note: str = ""
    reminder_plan: dict | None = None
    participant_names: list[str] | None = None
    immediate_reminder: bool = False
    feishu_success: bool = False
    error: str = ""


class SolitaireActivityProcessor:
    def __init__(self, activity_service: ActivityService):
        self.activity_service = activity_service

    async def handle(self, event: Any) -> SolitaireProcessResult:
        result = await self.activity_service.upsert_from_solitaire(event)
        if not result.handled:
            return SolitaireProcessResult(handled=False)
        return SolitaireProcessResult(
            handled=True,
            activity_id=result.activity_id,
            is_new_activity=bool(getattr(result, "is_new_activity", False)),
            time_changed=getattr(result, "time_changed", False),
            approximate=getattr(result, "approximate", False),
            reply_body=getattr(result, "reply_body", ""),
            quoted_time=getattr(result, "quoted_time", ""),
            participant_count=result.participant_count,
            activity_subject=getattr(result, "activity_subject", ""),
            start_time=getattr(result, "start_time", ""),
            reminder_plan=getattr(result, "reminder_plan", None),
            time_normalization_note=getattr(result, "time_normalization_note", ""),
            participant_names=list(getattr(result, "participant_names", []) or []),
            immediate_reminder=bool(getattr(result, "immediate_reminder", False)),
            feishu_success=result.feishu_success,
            error=result.error,
        )
