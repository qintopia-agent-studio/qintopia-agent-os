"""News is a scoped extension of the existing Erhua private management surface."""
import asyncio
import json
import os
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from test_trusted_tools import Context, load


class DailyNewsTools(TestCase):
    def setUp(self):
        self.p = load("skills/person-foundation/__init__.py")
        self.shell = load("skills/qintopia-tools/variants/erhua/__init__.py", "news_shell")
        self.session = dict(platform="qiwe", conversation_type="direct", conversation_id="sim-person",
                            requester_user_id="sim-person", source_message_id="sim-message")
        self.shell._SPACE_TURN_POLICY_PLUGIN = SimpleNamespace(trusted_qiwe_turn_session=lambda: self.session)
        self.shell._PERSON_FOUNDATION_PLUGIN = self.p
        self.sent = []
        register = self.p.register
        self.p.register = lambda ctx, **kw: register(ctx, transport=self.transport, **kw)
        env = patch.dict(os.environ, {
            "QINTOPIA_PROFILE_ID": "erhua", "QINTOPIA_FOUNDATION_LOCAL_ENABLE": "1",
            "QINTOPIA_FOUNDATION_GATEWAY_ID": "sim-gateway",
            "QINTOPIA_ERHUA_PRIVATE_MANAGEMENT": "1",
            "QINTOPIA_ERHUA_MANAGEMENT_TOOLS": ",".join(self.p.MANAGEMENT_TOOLS),
            "QINTOPIA_ERHUA_DAILY_NEWS_MANAGEMENT": "1",
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.query = self.p.PREFIX + "management_query"
        self.prepare = self.p.PREFIX + "management_prepare"

    def transport(self, request):
        self.sent.append(request)
        return {"ok": True, "result": {"simulated": True, "external_send_executed": False}}

    def mount(self):
        ctx = Context()
        self.shell.register(ctx)
        return ctx.tools

    def test_same_profile_unload_and_remount(self):
        tools = self.mount()
        query = {"view": "news", "group": "在地群"}
        self.assertIn("news_preview", str(tools[self.query]["schema"]))
        self.assertTrue(json.loads(tools[self.query]["handler"](query))["ok"])
        self.assertEqual(self.sent[-1]["trusted_context"]["sender_id"], "sim-person")
        saved_handler = tools[self.prepare]["handler"]
        update = {"action": "news", "operation": "update", "group": "在地群",
                  "patch": {"time": "08:00", "days": [1, 2, 3, 4, 5], "settings": {"limit": 12}}}
        del os.environ["QINTOPIA_ERHUA_DAILY_NEWS_MANAGEMENT"]
        self.assertFalse(json.loads(saved_handler(update))["ok"])
        disabled = self.mount()
        self.assertEqual(set(disabled), set(tools))
        self.assertNotIn("news", str(disabled[self.prepare]["schema"]))
        self.assertTrue(json.loads(disabled[self.query]["handler"]({"view": "groups"}))["ok"])
        os.environ["QINTOPIA_ERHUA_DAILY_NEWS_MANAGEMENT"] = "1"
        self.assertFalse(json.loads(disabled[self.prepare]["handler"](update))["ok"])
        again = self.mount()
        self.assertFalse(json.loads(saved_handler(update))["ok"])
        self.assertTrue(json.loads(again[self.prepare]["handler"](update))["ok"])
        self.assertEqual(self.sent[-1]["arguments"], update)
        other = Context()
        self.p.register(other, agent_id="anan", session_provider=lambda: self.session)
        self.assertNotIn(self.prepare, other.tools)
        self.assertIn("qintopia_person_context", other.tools)
        self.session.update(conversation_type="group", conversation_id="sim-group")
        self.assertFalse(json.loads(again[self.prepare]["handler"](update))["ok"])
        self.assertEqual(len(self.sent), 3)

    def test_closed_schema_no_authority_or_arbitrary_execution(self):
        tools = self.mount()
        action = {"action": "news", "operation": "create", "group": "AI 群",
                  "patch": {"time": "09:00", "days": [1, 2, 3, 4, 5],
                            "settings": {"category": "ai", "preference": "开源", "exclude": ["娱乐"],
                                         "provider": "juhe_850", "limit": 15, "monday_hours": 72,
                                         "template": {"title": "AI 速读", "sources": "footer", "sentences": 1}}}}
        for args in [
            {**action, "actor": "owner"}, {**action, "chat_id": "sim-group"},
            {**action, "with_sample": "yes"},
            {**action, "operation": "approve_publish"},
            {"action": "news", "operation": "revoke_publish", "group": "AI 群", "plan": "guess"},
            {"action": "news", "operation": "approve_publish", "group": "AI 群", "with_sample": True},
            {"action": "grant", "application": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "group": "AI 群",
             "capability": "daily_news", "permissions": ["view", "approve_publish"]},
            {**action, "operation": "pause", "with_sample": True},
            {**action, "patch": {"time": "09:00", "clear_skip_date": True}},
            {**action, "operation": "update", "patch": {"skip_date": "2026-12-29", "clear_skip_date": True}},
            {**action, "operation": "update", "patch": {"clear_skip_date": False}},
            {**action, "patch": {"time": "09:00", "days": [1, 1]}},
            {**action, "patch": {"time": "09:00", "settings": {"url": "https://example.invalid"}}},
            {**action, "patch": {"time": "09:00", "settings": {"limit": True}}},
            {**action, "operation": "pause"}, {**action, "plan": "guessed"},
            {"action": "check_reply", "reply": "确认"}, {"action": "check_reply", "plan": "x"},
            {"action": "plan", "group": "在地群", "operation": "create"},
        ]:
            self.assertFalse(json.loads(tools[self.prepare]["handler"](args))["ok"], args)
        for args in [{"view": "news"}, {"view": "groups", "plan": "x"},
                     {"view": "news", "group": "AI 群", "settings": {"limit": 2}}]:
            self.assertFalse(json.loads(tools[self.query]["handler"](args))["ok"])
        self.assertFalse(self.sent)
        self.assertTrue(json.loads(tools[self.prepare]["handler"](action))["ok"])
        self.assertEqual(self.sent[-1]["arguments"], action)

    def test_preview_requires_query_mount_and_one_day_skip_can_be_cleared(self):
        os.environ["QINTOPIA_ERHUA_MANAGEMENT_TOOLS"] = "management_prepare"
        tools = self.mount()
        action = {"action": "news", "operation": "update", "group": "在地群",
                  "patch": {"clear_skip_date": True}}
        self.assertFalse(json.loads(tools[self.prepare]["handler"]({**action, "with_sample": True}))["ok"])
        self.assertFalse(self.sent)
        self.assertTrue(json.loads(tools[self.prepare]["handler"](action))["ok"])
        self.assertEqual(self.sent[-1]["arguments"], action)

    def test_interpreter_sees_only_the_mounted_business_fields(self):
        args = {"action": "news", "group": "AI 群", "operation": "update",
                "patch": {"days": list(range(1, 8)), "settings": {"template": {"layout": "spaced"}}}}
        plan = {"kind": "tool", "tool": "management_prepare", "arguments": args}
        llm = SimpleNamespace(acomplete=AsyncMock(return_value=SimpleNamespace(text=json.dumps(plan))))
        prompt = "把 AI 群改成每天都发，每条之间空一行。"
        # Simulated plans exercise the interpreter boundary, not model comprehension.
        for request in (prompt, "AI 群那版周末也别断，条目间松一行，其余别动。"):
            with self.subTest(request=request):
                result = asyncio.run(self.p.interpret(Context(llm), request))
                self.assertEqual(result, plan)
                self.assertEqual(llm.acomplete.call_args.kwargs["messages"][-1]["content"], request)
        self.assertIn("news_result", llm.acomplete.call_args.kwargs["messages"][0]["content"])
        for invalid in [
            {**plan, "arguments": {**args, "patch": {"days": [0, 8]}}},
            {**plan, "arguments": {**args, "actor": "owner"}},
            {**plan, "arguments": {"action": "check_reply", "reply": "同意"}},
            {**plan, "tool": "send_to_group"},
            {"kind": "success", "sent": True},
        ]:
            with self.subTest(invalid=invalid):
                llm.acomplete.return_value = SimpleNamespace(text=json.dumps(invalid))
                answer = asyncio.run(self.p.interpret(Context(llm), "上面只是举个例子，别改。"))
                self.assertEqual(answer["kind"], "clarify")
        llm.acomplete.return_value = SimpleNamespace(text=json.dumps(plan))
        del os.environ["QINTOPIA_ERHUA_DAILY_NEWS_MANAGEMENT"]
        self.assertEqual(asyncio.run(self.p.interpret(Context(llm), prompt))["kind"], "clarify")
        self.assertNotIn("news_result", llm.acomplete.call_args.kwargs["messages"][0]["content"])
        self.assertFalse(self.sent)
