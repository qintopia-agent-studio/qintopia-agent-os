"""Local occurrence-table projection; no provider or real group calls."""

import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import adapter
from solitaire.activity_service import ActivityService
from solitaire.feishu_writer import FeishuActivityMapping, FeishuActivityWriter, FeishuWriteResult
from solitaire.parser import ActivityRecord
from solitaire.reminder import ReminderWorker, ReminderWorkerConfig
from solitaire.reminder_policy import ReminderPolicy
from solitaire.repository import ActivityRepository


DUE = datetime(2026, 9, 17, 10, 30, tzinfo=timezone.utc)
AT, STATUS = "activity_reminder_at", "activity_reminder_status"


class ReminderProjectionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"QIWE_ACTIVITY_TIMEZONE": "Asia/Shanghai"})
        env.start()
        self.addCleanup(env.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = ActivityRepository(temp.name, ReminderPolicy())
        self.logs = Path(temp.name) / "solitaire"
        self.activity = ActivityRecord("simulated-activity", "simulated-room", "simulated-message", "simulated-author",
                                       "模拟活动", start_time="2026-09-17 19:00",
                                       first_seen_at="2026-09-17T08:00:00+00:00", last_seen_at="2026-09-17T08:00:00+00:00")
        mapping = FeishuActivityMapping(enabled=True, fields={"activity_id": "活动ID", AT: "活动前提醒时间", STATUS: "活动前提醒状态"},
                                        field_types={AT: "datetime"})
        self.service = ActivityService(self.repo, FeishuActivityWriter(mapping))
        self.send = AsyncMock(return_value=SimpleNamespace(success=True, message_id="simulated-send", raw_response={"code": 0, "data": {"isSendSuccess": 1}}))
        self.worker = ReminderWorker(ReminderWorkerConfig(enabled=True, dry_run=False), self.service, self.send)

    def project(self):
        return self.repo.get_activity_for_feishu(self.activity.activity_id)

    async def test_failed_table_write_leaves_send_terminal_and_only_retries_table(self):
        self.service.upsert_activity(self.activity)
        self.assertEqual(self.project()[STATUS], "未发送")
        self.assertEqual(self.project()[AT], DUE.isoformat())
        failure = FeishuWriteResult(False, "live", error="simulated write failure", retryable=True)
        with patch.object(self.service, "schedule_feishu_sync", side_effect=self.service.sync_feishu), \
             patch.object(self.service.writer, "write", return_value=failure) as write:
            self.assertEqual((await self.worker.run_once(DUE)).sent, 1)
            self.assertEqual(write.call_args.args[0][STATUS], "已发送")
            self.assertEqual(write.call_args.args[0][AT], DUE.isoformat())
        self.assertEqual(json.loads((self.logs / "feishu_retry.jsonl").read_text())["activity_id"], self.activity.activity_id)
        self.assertEqual((await self.worker.run_once(DUE)).scanned, 0)
        self.send.assert_awaited_once()
        self.assertEqual(self.project()[STATUS], "已发送")

    @unittest.skipUnless(adapter.AIOHTTP_AVAILABLE, "requires aiohttp for loopback transport")
    async def test_gateway_receipt_reaches_internal_attempt_and_ledger(self):
        from aiohttp import web

        calls = []

        async def receive(request):
            calls.append((await request.json())["params"]["toId"])
            return web.json_response({"code": 0, "data": {"isSendSuccess": 1, "msgServerId": 734}})

        app = web.Application()
        app.router.add_post("/simulated", receive)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        gateway = adapter.QiWeAdapter(type("Config", (), {"extra": {}})())
        gateway.qiwe.api_url = f"http://127.0.0.1:{runner.addresses[0][1]}/simulated"
        gateway.qiwe.send_enabled, gateway.qiwe.token = True, "simulated"
        self.service.upsert_activity(self.activity)
        self.worker.send_func = gateway._send_activity_reminder
        with patch.object(self.service, "schedule_feishu_sync"):
            self.assertEqual((await self.worker.run_once(DUE)).sent, 1)
            self.assertEqual((await self.worker.run_once(DUE)).scanned, 0)
        self.assertEqual(calls, ["simulated-room"])
        ledger = json.loads((self.logs / "reminders.json").read_text())
        saved = next(iter(ledger.values()))["send_result"]
        self.assertEqual(saved["message_id"], "734")
        self.assertEqual(saved["outcome"], "accepted")
        self.assertEqual(json.loads((self.logs / "reminder_sends.jsonl").read_text())["result"], saved)

    async def test_local_refusal_is_recorded_separately_without_replay(self):
        self.service.upsert_activity(self.activity)
        self.send.return_value = SimpleNamespace(success=False, raw_response={"outcome": "not_submitted"})
        self.assertEqual((await self.worker.run_once(DUE)).failed, 1)
        ledger = json.loads((self.logs / "reminders.json").read_text())
        self.assertEqual(next(iter(ledger.values()))["send_result"]["outcome"], "not_submitted")
        self.assertNotIn(STATUS, self.project())
        self.assertEqual((await self.worker.run_once(DUE)).scanned, 0)
        self.send.assert_awaited_once()

    async def test_unknown_and_malformed_ack_preserve_no_status_and_never_replay(self):
        for i, response in enumerate([None, SimpleNamespace(success="false"), SimpleNamespace(success=True, dry_run=True),
                                      SimpleNamespace(success=True, raw_response={"dryRun": True}),
                                      SimpleNamespace(success=True, raw_response={"skipped": "NO_REPLY"}),
                                      SimpleNamespace(success=True, message_id="only"),
                                      SimpleNamespace(success=True, raw_response={"code": 0, "data":{"msgServerId": 123}}),
                                      SimpleNamespace(success=True, raw_response={"code": 0, "data":{"isSendSuccess": 1, "toId":"other"}}),
                                      SimpleNamespace(success=True, raw_response={"code": 0}),
                                      SimpleNamespace(success=True, raw_response={"code": 0, "data": [{"isSendSuccess": 0}]}),
                                      TimeoutError("simulated lost response")]):
            with self.subTest(i=i):
                self.activity.activity_id = f"simulated-{i}"
                self.service.upsert_activity(self.activity)
                self.send.return_value = response
                self.send.side_effect = response if isinstance(response, Exception) else None
                with patch.object(self.service, "schedule_feishu_sync") as sync:
                    self.assertEqual((await self.worker.run_once(DUE)).failed, 1)
                    sync.assert_not_called()
                self.assertEqual(self.project()[AT], DUE.isoformat())
                self.assertNotIn(STATUS, self.project())
                self.assertEqual((await self.worker.run_once(DUE)).scanned, 0)

    async def test_preview_and_legacy_mapping_do_not_sync_send_outcomes(self):
        self.service.upsert_activity(self.activity)
        with patch.object(self.service, "schedule_feishu_sync") as sync:
            self.worker.config.dry_run = True
            self.assertEqual((await self.worker.run_once(DUE)).previewed, 1)
            self.assertEqual(self.project()[STATUS], "未发送")
            self.worker.config.dry_run = False
            self.service.writer.mapping.fields.pop(STATUS)
            self.assertEqual((await self.worker.run_once(DUE)).sent, 1)
            sync.assert_not_called()

    def test_multiple_offsets_omit_both_columns(self):
        self.repo.reminder_policy.default = ["30m", "1h"]
        self.service.upsert_activity(self.activity)
        self.assertNotIn(AT, self.project())
        self.assertNotIn(STATUS, self.project())

    def test_explicitly_elapsed_first_plan_is_not_applicable(self):
        self.activity.first_seen_at = self.activity.last_seen_at = "2026-09-17T10:55:00+00:00"
        self.service.upsert_activity(self.activity)
        self.assertNotIn(AT, self.project())
        self.assertEqual(self.project()[STATUS], "不适用")

    async def test_provider_receipt_projects_and_legacy_sent_flag_is_not_proof(self):
        self.service.upsert_activity(self.activity)
        self.send.return_value = SimpleNamespace(success=True, raw_response={"code": 0, "data": [{"isSendSuccess": 1}]})
        with patch.object(self.service, "schedule_feishu_sync"):
            self.assertEqual((await self.worker.run_once(DUE)).sent, 1)
        self.assertEqual(self.project()[STATUS], "已发送")
        path = self.logs / "reminders.json"
        legacy = json.loads(path.read_text())
        next(iter(legacy.values()))["send_result"].pop("confirmed_live")
        path.write_text(json.dumps(legacy))
        self.assertNotIn(STATUS, self.project())
        self.assertEqual((await self.worker.run_once(DUE)).scanned, 0)
        self.send.assert_awaited_once()

    async def test_reschedule_cannot_borrow_previous_success(self):
        self.service.upsert_activity(self.activity)
        with patch.object(self.service, "schedule_feishu_sync"):
            self.assertEqual((await self.worker.run_once(DUE)).sent, 1)
        self.activity.start_time = "2026-09-17 20:00"
        self.service.upsert_activity(self.activity)
        self.assertNotEqual(self.project()[AT], DUE.isoformat())
        self.assertEqual(self.project()[STATUS], "未发送")
