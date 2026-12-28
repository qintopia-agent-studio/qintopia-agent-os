"""Simulated solitaire intake → activity diary and reminder delivery; no network."""

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from passive_pipeline import PassiveEventPipeline, PassivePipelineConfig
from solitaire.llm_parser import HermesSolitaireContentParser
from solitaire.reminder import ReminderWorker, ReminderWorkerConfig


MAPPING = Path(__file__).resolve().parents[1] / "docs/examples/activity-diary-occurrence.mapping.json"
GROUP = "simulated-diary-group"
CREATED = datetime(2026, 9, 17, 0, tzinfo=timezone.utc)  # 08:00 Shanghai
START = datetime(2026, 9, 18, 2, tzinfo=timezone.utc)  # 10:00 Shanghai
DUE = START - timedelta(minutes=30)
AGENDA = "明天家庭日，10点社区一楼集合，下午4点游戏晚上8点观影"


class FirstActivityDiaryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, {
            "QIWE_ACTIVITY_FEISHU_MAPPING": str(MAPPING),
            "QIWE_ACTIVITY_TIMEZONE": "Asia/Shanghai",
            "QINTOPIA_FEISHU_ACTIVITY_ALLOWED_GROUPS": GROUP,
            "QINTOPIA_FEISHU_ACTIVITY_WRITE_ENABLE": "true",
            "QINTOPIA_FEISHU_ACTIVITY_APP_TOKEN": "simulated-app",
            "QINTOPIA_FEISHU_ACTIVITY_TABLE_ID": "simulated-table",
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.complete = AsyncMock()
        self.pipeline = PassiveEventPipeline(
            PassivePipelineConfig(enabled=True, passive_enabled=True, solitaire_enabled=True,
                                  state_dir=temp.name, allowed_groups=[GROUP]),
            HermesSolitaireContentParser(SimpleNamespace(acomplete=self.complete)),
        )
        service = self.pipeline.activity_service
        writer = service.writer
        self.rows = {}
        self.writes = []
        self.records_path = "/bitable/v1/apps/simulated-app/tables/simulated-table/records"
        writer.mapping.enabled = True
        writer.mapping.mode = "live"
        # Use the real mapping, writer, activity → record ID ledger and schedule hook.
        # Dispatch synchronously so each sequential snapshot sees its completed write.
        for stub in (patch.object(writer, "_tenant_access_token", return_value="simulated-token"),
                     patch.object(writer, "_request", side_effect=self.table_request),
                     patch.object(service, "schedule_feishu_sync", side_effect=service.sync_feishu)):
            stub.start()
            self.addCleanup(stub.stop)
        self.send = AsyncMock(return_value=SimpleNamespace(success=True, message_id="simulated-send", raw_response={"code": 0, "data": {"isSendSuccess": 1}}))
        self.worker = ReminderWorker(ReminderWorkerConfig(enabled=True, dry_run=False, allowed_groups=[GROUP]),
                                     service, self.send)

    def table_request(self, path, token, payload, *, method, body=True):
        if method == "GET":
            self.assertEqual(path, self.records_path.rsplit("/", 1)[0] + "/fields?page_size=200")
            self.assertFalse(body)
            return {"code": 0, "data": {"items": [
                {"field_name": "活动地点", "type": 3, "property": {"options": [{"name": "社区一楼"}]}},
                {"field_name": "活动类型", "type": 3, "property": {"options": [{"name": "Family Day"}]}},
            ]}}
        if (method, path) == ("POST", self.records_path + "/search"):
            condition, = payload["filter"]["conditions"]
            matches = [{"record_id": key} for key, row in self.rows.items()
                       if row[condition["field_name"]] in condition["value"]]
            return {"data": {"items": matches}}
        if (method, path) == ("POST", self.records_path):
            record_id = f"simulated-row-{len(self.rows) + 1}"
        else:
            self.assertEqual(method, "PUT")
            record_id = path.rsplit("/", 1)[-1]
            self.assertEqual(path, f"{self.records_path}/{record_id}")
            self.assertIn(record_id, self.rows)
        self.rows.setdefault(record_id, {}).update(payload["fields"])
        self.writes.append((method, record_id))
        return {"data": {"record": {"record_id": record_id}}}

    async def snapshot(self, message_id, seen, names):
        text = AGENDA + "\n\n" + "\n".join(f"{i}. {name}" for i, name in enumerate(names, 1))
        self.complete.return_value = SimpleNamespace(text=json.dumps({
            "is_activity": True, "activity_subject": "明天家庭日", "activity_type": "社区活动",
            "activity_location": "社区一楼", "activity_detail": AGENDA, "start_time": "10点社区一楼集合", "participant_names": names,
            "promo_text": "欢迎参与家庭日",
            "time_facts": {"date_text": "明天", "time_text": "10点", "clock_24h": "10:00"},
        }))
        return await self.pipeline.handle(SimpleNamespace(
            message_kind="solitaire", text=text, timestamp=seen, group_id=GROUP,
            event_id=message_id, sender_id="simulated-author",
            raw_event_ref={"msgData": {"solitaireInfo": {"timestamp": CREATED.timestamp()}}},
        ))

    async def test_first_activity_and_signup_update_share_one_diary_row_and_reminder(self):
        first = await self.snapshot("first", CREATED, ["模拟甲"])
        self.assertTrue(first.is_new_activity)
        self.assertEqual(first.reminder_plan["due_at"], [DUE.isoformat()])
        record_id, = self.rows
        first_row = self.rows[record_id]
        self.assertEqual(first_row["活动ID"], first.activity_id)
        self.assertEqual(first_row["活动计划时间"], int(START.timestamp() * 1000))
        self.assertEqual(first_row["参与人数"], 1)
        self.assertEqual(first_row["活动前提醒时间"], int(DUE.timestamp() * 1000))
        self.assertEqual(first_row["活动前提醒状态"], "未发送")
        self.assertEqual(first_row["活动地点"], "社区一楼")
        self.assertEqual(first_row["活动类型"], "Family Day")
        self.assertEqual(first_row["群接龙原文"], AGENDA + "\n\n1. 模拟甲")
        self.rows[record_id].update({"补录状态": "已补录", "活动状态": "已完成"})
        updated = await self.snapshot("signup", CREATED + timedelta(hours=18), ["模拟甲", "模拟乙"])
        self.assertFalse(updated.is_new_activity)
        self.assertEqual(updated.activity_id, first.activity_id)
        self.assertEqual(updated.reminder_plan["due_at"], first.reminder_plan["due_at"])
        self.assertEqual(self.writes, [("POST", record_id), ("PUT", record_id)])
        row = self.rows[record_id]
        self.assertEqual(row["活动计划时间"], first_row["活动计划时间"])
        self.assertEqual((row["活动状态"], row["补录状态"]), ("已完成", "已补录"))
        self.assertTrue(row["群接龙原文"].endswith("2. 模拟乙"))
        self.assertEqual(row["参与人数"], 2)
        self.assertEqual(row["参与人名单"], "模拟甲\n模拟乙")
        self.assertEqual(row["最后接龙消息ID"], "signup")
        self.assertEqual((await self.worker.run_once(DUE)).sent, 1)
        self.assertEqual((await self.worker.run_once(START + timedelta(hours=10))).sent, 0)
        self.send.assert_awaited_once()

    async def test_approximate_start_then_edit_updates_one_row_and_replaces_pending_send(self):
        old_due = CREATED + timedelta(hours=11, minutes=30)
        new_due = old_due + timedelta(minutes=15)
        for i, (token, clock) in enumerate((("八点左右", ""), ("八点十五分", "20:15"), ("八点十五分", "20:15"))):
            body = f"今晚读书会，{token}开始"
            self.complete.return_value = SimpleNamespace(text=json.dumps({
                "is_activity": True, "activity_subject": "读书会", "activity_identity": body,
                "activity_type": "社区活动", "activity_detail": body, "start_time": token,
                "time_facts": {"date_text": "今晚", "time_text": token, "clock_24h": clock},
                "participant_names": ["模拟甲"], "promo_text": "欢迎参与", "reply_body": "今晚读书会，一起来吧！",
            }))
            text = body + "\n\n1. 模拟甲"
            result = await self.pipeline.handle(SimpleNamespace(
                message_kind="solitaire", text=text, timestamp=CREATED + timedelta(minutes=i), group_id=GROUP,
                event_id=f"snapshot-{i}", sender_id="simulated-member",
                raw_event_ref={"msgData": {"solitaireInfo": {"authorId": "simulated-author", "timestamp": CREATED.timestamp()}}},
            ))
            self.assertEqual(self.complete.await_count, i + 1)
            self.assertEqual(result.time_changed, i == 1)
            record_id, = self.rows
            row = self.rows[record_id]
            self.assertEqual(row["群接龙原文"], text)
            self.assertNotIn("一起来吧", str(row))
            self.assertEqual(row["活动前提醒时间"], int((new_due if i else old_due).timestamp() * 1000))
            if not i:
                row["补录状态"] = "已补录"
            self.assertEqual(row["补录状态"], "已补录")
        self.assertEqual((await self.worker.run_once(old_due)).scanned, 0)
        self.assertEqual((await self.worker.run_once(new_due)).sent, 1)
        self.assertEqual((await self.worker.run_once(new_due)).scanned, 0)
        self.send.assert_awaited_once()
        self.assertEqual(self.rows[record_id]["活动前提醒状态"], "已发送")

    async def test_after_reminder_deadline_but_before_start_still_writes_diary(self):
        late = DUE + timedelta(minutes=15)
        result = await self.snapshot("after-deadline", late, ["模拟甲"])
        record_id, = self.rows
        self.assertEqual(self.rows[record_id]["活动计划时间"], int(START.timestamp() * 1000))
        self.assertEqual(result.reminder_plan["reason"], "reminder_window_elapsed")
        # The first acknowledgement may mention the imminent start; the worker
        # must not send a separate catch-up reminder.
        self.assertTrue(result.immediate_reminder)
        self.assertEqual((await self.worker.run_once(late)).sent, 0)
        self.send.assert_not_awaited()

    async def test_late_first_snapshot_records_original_start_but_never_backfills(self):
        late = START + timedelta(minutes=1)  # Afternoon and evening agenda items are still ahead.
        result = await self.snapshot("late", late, ["模拟甲"])
        self.assertTrue(result.is_new_activity)
        record_id, = self.rows
        self.assertEqual(self.rows[record_id]["活动计划时间"], int(START.timestamp() * 1000))
        self.assertEqual(result.reminder_plan["reason"], "activity_started")
        self.assertFalse(result.immediate_reminder)
        for now in (late, START + timedelta(hours=5, minutes=30), START + timedelta(hours=9, minutes=30)):
            self.assertEqual((await self.worker.run_once(now)).sent, 0)
        self.send.assert_not_awaited()
