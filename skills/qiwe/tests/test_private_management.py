"""Erhua model-first ingress. No real gateway, transport or external send."""
import asyncio
import itertools
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import adapter


class ManagementIngress(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = patch.dict(os.environ, {
            "HOME": home.name,
            "HERMES_HOME": str(Path(home.name) / ".hermes/profiles/erhua"),
            "QINTOPIA_ERHUA_PRIVATE_MANAGEMENT": "1",
            "QINTOPIA_ERHUA_COMFORT_PRIVATE_ADMIN": "1",
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.ids = itertools.count()
        self.a = a = adapter.QiWeAdapter.__new__(adapter.QiWeAdapter)
        a.qiwe = adapter.QiWeConfig(guid="sim-device", bot_user_id="sim-bot")
        a._comfort_tool = adapter._PrivateComfortTool()
        a._dispatch_tasks = set()
        a._is_duplicate = Mock(return_value=False)
        a._chart_replies = Mock()
        a._auditor = Mock()
        a._identity_resolver = Mock(resolve=AsyncMock(return_value=adapter.QiWeIdentity("sim-actor", "模拟")))
        a._resolve_group_display_name = AsyncMock(return_value="")
        a._prepare_answer_context = AsyncMock(return_value={})
        a._prepare_space_turn_policy_context = AsyncMock(return_value={})
        a._reply_comfort_private = AsyncMock()
        a._nats_capture = AsyncMock()
        a.build_source = Mock(side_effect=lambda **kwargs: kwargs)
        a.handle_message = AsyncMock()
        a.send = AsyncMock()

    async def accept(self, text, authenticated=True, **overrides):
        event = {"cmd": 15000, "msgType": 2, "timestamp": int(time.time()),
                 "msgUniqueIdentifier": f"sim-msg-{next(self.ids)}",
                 "userId": "sim-bot", "senderId": "sim-actor", "guid": "sim-device",
                 "fromRoomId": 0, "msgData": {"content": text}, **overrides}
        parsed = adapter.parse_qiwe_payload({"data": [event]}, direct_allow_all=True, bot_user_id="sim-bot")
        with patch("adapter._store_recent_message_context"):
            self.a._accept_parsed_webhook(parsed, ingress_auth_verified=authenticated)
            await asyncio.gather(*self.a._dispatch_tasks)
        return dict(platform="qiwe", conversation_type="direct", conversation_id=parsed.chat_id,
                    requester_user_id=parsed.sender_id, source_message_id=parsed.message_id)

    async def test_no_text_selects_a_worker_before_hermes(self):
        phrases = ["我是二花的管理员吗？", "我是二花的管理员么", "二花，我是你的管理员吗？",
                   "我在你这儿能管哪些群？", "同意刚才这条申请", "取消他的权限",
                   "现在往居民群发一条舒适区提醒", "先别停", "暂停会怎样？", "今天天气怎么样"]
        with patch.object(self.a, "_is_comfort_private_request", side_effect=AssertionError("legacy intent bypass")):
            for text in phrases:
                await self.accept(text)
        self.assertEqual([call.args[0].text for call in self.a.handle_message.await_args_list], phrases)
        self.assertIn("qintopia_person_management_query", self.a.handle_message.await_args.args[0].channel_prompt)
        self.assertEqual(self.a._nats_capture.publish_raw_durable.await_count, len(phrases))
        self.assertEqual(self.a._nats_capture.publish_message.await_count, len(phrases))
        self.a._nats_capture.publish_capture.assert_not_awaited()
        protected = self.a._nats_capture.publish_raw_durable.await_args.args[0]
        self.assertEqual(protected["payload"]["data"]["msgData"]["content"], phrases[-1])
        self.assertFalse(protected["ingress_auth_verified"])
        self.a._reply_comfort_private.assert_not_awaited()
        self.a.send.assert_not_awaited()
        os.environ["QINTOPIA_ERHUA_PRIVATE_MANAGEMENT"] = "0"
        await self.accept(phrases[0])
        self.a._reply_comfort_private.assert_awaited_once()

    async def test_evidence_failure_keeps_normal_chat_and_untrusted_capture(self):
        self.a._nats_capture.publish_raw_durable.side_effect = TimeoutError()
        await self.accept("我是管理员么")
        self.a.handle_message.assert_awaited_once()
        raw, _ = self.a._nats_capture.publish_capture.await_args.args
        self.assertFalse(raw["ingress_auth_verified"])
        self.a._nats_capture.publish_message.assert_not_awaited()
        self.a._reply_comfort_private.assert_not_awaited()

    async def test_remount_invalidates_pending_comfort_turns(self):
        session = await self.accept("现在往居民群发一条舒适区提醒")
        ctx = Mock()
        adapter.register(ctx)
        names = {call.kwargs["name"] for call in ctx.register_tool.call_args_list}
        self.assertIn("qiwe_comfort_private", names)
        with patch("adapter.trusted_qiwe_turn_session", return_value=session):
            self.assertIn("error", json.loads(await self.a._comfort_tool.handle({})))
        os.environ["HERMES_HOME"] = str(Path.home() / ".hermes/profiles/anan")
        other = Mock()
        adapter.register(other)
        self.assertNotIn("qiwe_comfort_private", {call.kwargs["name"] for call in other.register_tool.call_args_list})

    async def test_unverified_or_unstable_turns_cannot_call_management(self):
        for params in ({"authenticated": False}, {"guid": "elsewhere"}, {"msgUniqueIdentifier": ""}, {"senderId": "0"},
                       {"userId": "other-bot"}, {"senderId": "", "fromUser": "fallback"}):
            session = await self.accept("现在往居民群发一条舒适区提醒", **params)
            with patch("adapter.trusted_qiwe_turn_session", return_value=session):
                self.assertIn("error", json.loads(await self.a._comfort_tool.handle({})))
        self.a._nats_capture.publish_raw_durable.assert_not_awaited()
        self.a._reply_comfort_private.assert_not_awaited()

    async def test_comfort_tool_bound_to_current_turn_and_not_ambiguous_shortcuts(self):
        with patch.object(adapter.QiWeAdapter, "_run_comfort_private", new=AsyncMock(return_value="模拟回执")) as run:
            for phrase in ("同意刚才这条申请", "取消他的权限", "我是二花的管理员吗？"):
                session = await self.accept(phrase)
                with patch("adapter.trusted_qiwe_turn_session", return_value=session):
                    self.assertIn("error", json.loads(await self.a._comfort_tool.handle({})))
            run.assert_not_awaited()
            text = "现在往居民群发一条舒适区提醒"
            session = await self.accept(text)
            forged = dict(session, conversation_id="imitator", requester_user_id="imitator")
            with patch("adapter.trusted_qiwe_turn_session", return_value=forged):
                self.assertIn("error", json.loads(await self.a._comfort_tool.handle({})))
            with patch("adapter.trusted_qiwe_turn_session", return_value=session):
                self.assertIn("error", json.loads(await self.a._comfort_tool.handle({"text": text})))
                result = json.loads(await self.a._comfort_tool.handle({}))
                self.assertEqual(result["reply"], "模拟回执")
                self.assertIn("error", json.loads(await self.a._comfort_tool.handle({})))
            run.assert_awaited_once()
            self.assertEqual(run.await_args.args[0]["actor"], "sim-actor")
            self.assertEqual(run.await_args.args[1], "send-invitation")
            self.a.send.assert_not_awaited()
