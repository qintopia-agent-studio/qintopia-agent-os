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
from uuid import UUID

import adapter


class ManagementIngress(unittest.IsolatedAsyncioTestCase):
    async def test_management_preview_uses_only_confirmed_account_bound_text(self):
        import hashlib
        config = adapter.QiWeConfig(guid="sim-device", bot_user_id="sim-bot", send_enabled=True)
        session = dict(conversation_type="direct", conversation_id="peer", requester_user_id="peer")
        body = {"method": "/msg/sendText", "params": {"guid": config.guid, "toId": "peer", "content": "模拟预览"}}
        foundation = Mock()
        with patch.dict("sys.modules", qintopia_person_foundation=foundation), \
                patch.object(adapter, "trusted_qiwe_turn_session", return_value=session):
            for data in ({"msgServerId": "10"}, {"isSendSuccess": 1},
                         {"isSendSuccess": 1, "msgServerId": "10", "toId": "other"},
                         {"isSendSuccess": 1, "msgServerId": "10", "msgUniqueIdentifier": "sim"}):
                result = adapter.SendResult(success=True, raw_response={"code": 0, "data": data})
                await adapter._record_management_preview(config, body, result)
        foundation.record_management_preview.assert_called_once()
        args = foundation.record_management_preview.call_args.kwargs
        self.assertEqual(args["display_hash"], hashlib.sha256("模拟预览".encode()).hexdigest())
        self.assertEqual(args["delivery_alias_hash"], hashlib.sha256(b"sim-device\nsim-bot\n10").hexdigest())

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = patch.dict(os.environ, {
            "HOME": home.name,
            "HERMES_HOME": str(Path(home.name) / ".hermes/profiles/erhua"),
            "QINTOPIA_ERHUA_PRIVATE_MANAGEMENT": "1",
            "QINTOPIA_ERHUA_MANAGEMENT_TOOLS": "management_prepare",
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
        a._schedule_passive_pipeline = Mock()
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

    def event(self, text, **overrides):
        return {"cmd": 15000, "msgType": 2, "timestamp": int(time.time()),
                "msgUniqueIdentifier": f"sim-msg-{next(self.ids)}",
                "userId": "sim-bot", "senderId": "sim-actor", "guid": "sim-device",
                "fromRoomId": 0, "msgData": {"content": text}, **overrides}

    async def accept(self, text, authenticated=True, **overrides):
        event = self.event(text, **overrides)
        parsed = adapter.parse_qiwe_payload({"data": [event]}, direct_allow_all=True, bot_user_id="sim-bot")
        with patch("adapter._store_recent_message_context"):
            self.a._accept_parsed_webhook(parsed, ingress_auth_verified=authenticated)
            await asyncio.gather(*self.a._dispatch_tasks)
        return dict(platform="qiwe", conversation_type="direct", conversation_id=parsed.chat_id,
                    requester_user_id=parsed.sender_id, source_message_id=parsed.message_id)

    def protected(self):
        return [call.args[0] for call in self.a._nats_capture.publish_raw_durable.await_args_list]

    async def test_private_turns_are_gateway_owned_and_only_on_protected_raw(self):
        forged = "11111111-1111-4111-8111-111111111111"
        await self.accept("预览", management_turn_id=forged, management_previous_turn_id=forged)
        await self.accept("其他人", senderId="sim-peer")
        await self.accept("其他账号", userId="other")
        await self.accept("其他设备", guid="other")
        await self.accept("未认证", authenticated=False)
        await self.accept("群聊", fromRoomId="sim-room")
        await self.accept("确认")
        first, peer, last = self.protected()
        for raw in (first, peer, last):
            turn = UUID(raw["management_turn_id"])
            self.assertEqual(turn.version, 4)
            self.assertEqual(str(turn), raw["management_turn_id"])
            self.assertNotEqual(str(turn), forged)
        self.assertNotIn("management_previous_turn_id", first)
        self.assertNotIn("management_previous_turn_id", peer)
        self.assertEqual(last["management_previous_turn_id"], first["management_turn_id"])
        self.assertNotIn("management_turn_id", last["payload"]["data"])
        for publisher in (self.a._nats_capture.publish_capture, self.a._nats_capture.publish_message):
            for call in publisher.await_args_list:
                for event in call.args:
                    self.assertNotIn("management_turn_id", event)
                    self.assertNotIn("management_previous_turn_id", event)

    async def test_uncertain_origins_and_non_text_interrupt_before_dispatch(self):
        for changes in ({"userId": None}, {"guid": ""}, {"guid": False},
                        {"userId": "other", "receiverId": "sim-bot"},
                        {"senderId": "sim-peer", "fromUserId": "sim-actor"},
                        {"senderId": "0", "fromUser": "sim-actor", "guid": None},
                        {"msgType": 7}, {"msgUniqueIdentifier": ""}):
            with self.subTest(changes=changes):
                await self.accept("预览")
                preview = self.protected()[-1]["management_turn_id"]
                await self.accept("等等", **changes)
                await self.accept("确认")
                self.assertNotEqual(self.protected()[-1].get("management_previous_turn_id"), preview)

    async def test_duplicate_does_not_restore_preview_and_reused_object_gets_fresh_id(self):
        parsed = adapter.parse_qiwe_payload({"data": self.event("预览")}, direct_allow_all=True)
        self.a._is_duplicate.side_effect = [False, False, True, False]
        with patch("adapter._store_recent_message_context"):
            self.a._accept_parsed_webhook(parsed, ingress_auth_verified=True)
            await self.accept("先等等")
            duplicate = self.a._accept_parsed_webhook(parsed, ingress_auth_verified=True)
            await self.accept("确认")
        self.assertEqual(duplicate["reason"], "duplicate_message")
        first, interruption, replay, last = self.protected()
        self.assertNotEqual(first["management_turn_id"], replay["management_turn_id"])
        self.assertEqual(replay["management_previous_turn_id"], interruption["management_turn_id"])
        self.assertEqual(last["management_previous_turn_id"], replay["management_turn_id"])

    async def test_eviction_and_new_gateway_do_not_continue_previous_chain(self):
        with patch.object(adapter, "MAX_MANAGEMENT_TURN_CHAINS", 1):
            await self.accept("预览")
            await self.accept("其他人", senderId="sim-peer")
            await self.accept("确认")
        self.assertNotIn("management_previous_turn_id", self.protected()[-1])
        restarted = adapter.QiWeAdapter.__new__(adapter.QiWeAdapter)
        parsed = adapter.parse_qiwe_payload({"data": self.event("确认")}, direct_allow_all=True)
        self.assertNotIn("management_previous_turn_id", restarted._issue_management_turn(parsed, ingress_auth_verified=True))

    async def test_delayed_identity_resolution_cannot_reorder_private_turns(self):
        started, release = asyncio.Event(), asyncio.Event()

        async def resolve(parsed):
            if parsed.text == "等等":
                started.set()
                await release.wait()
            return adapter.QiWeIdentity(parsed.sender_id, "模拟")

        self.a._identity_resolver.resolve.side_effect = resolve
        self.a._dispatch_message_safe = AsyncMock()
        await self.accept("预览")
        with patch("adapter._store_recent_message_context"):
            for text in ("等等", "确认"):
                parsed = adapter.parse_qiwe_payload({"data": self.event(text)}, direct_allow_all=True)
                self.a._accept_parsed_webhook(parsed, ingress_auth_verified=True)
                if text == "等等":
                    await asyncio.wait_for(started.wait(), timeout=1)
                    pending = set(self.a._dispatch_tasks)
            await asyncio.gather(*(self.a._dispatch_tasks - pending))
            release.set()
            await asyncio.gather(*pending)
        first, last, delayed = self.protected()
        self.assertEqual(last["payload"]["data"]["msgData"]["content"], "确认")
        self.assertEqual(delayed["management_previous_turn_id"], first["management_turn_id"])
        self.assertEqual(last["management_previous_turn_id"], delayed["management_turn_id"])

    async def test_batch_issues_before_sibling_system_ack(self):
        started, release = asyncio.Event(), asyncio.Event()

        async def publish(raw, *, message_id):
            if message_id == "sim-system":
                started.set()
                await release.wait()

        self.a._nats_capture.publish_raw_durable.side_effect = publish
        self.a.qiwe.webhook_auth_required = self.a.qiwe.direct_allow_all = True
        self.a.qiwe.system_event_durable_capture_enabled = True
        self.a.qiwe.webhook_auth_token = "sim-token"
        request = Mock(headers={adapter.QIWE_WEBHOOK_AUTH_HEADER: "sim-token"})
        batch = [self.event("预览"), self.event("等等"),
                 self.event("", msgUniqueIdentifier="sim-system", fromRoomId="sim-room", newMsgType="GROUP_MEMBER_ADD")]
        request.read = AsyncMock(return_value=json.dumps({"data": batch}).encode())
        with patch("adapter.web", Mock()), patch("adapter._store_recent_message_context"):
            waiting = asyncio.create_task(self.a._handle_webhook(request))
            await asyncio.wait_for(started.wait(), timeout=1)
            await self.accept("确认")
            release.set()
            await waiting
            await asyncio.gather(*self.a._dispatch_tasks)
        system, last, first, interruption = self.protected()
        self.assertNotIn("management_turn_id", system)
        self.assertNotIn("management_previous_turn_id", first)
        self.assertEqual(interruption["management_previous_turn_id"], first["management_turn_id"])
        self.assertEqual(last["management_previous_turn_id"], interruption["management_turn_id"])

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
        raw, message = self.a._nats_capture.publish_capture.await_args.args
        self.assertIn("management_turn_id", self.protected()[0])
        self.assertNotIn("management_turn_id", raw)
        self.assertNotIn("management_turn_id", message)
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
