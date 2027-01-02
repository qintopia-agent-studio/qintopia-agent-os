"""Same-profile mount lifecycle and hostile model outputs, without a live channel."""
import asyncio
import json
import os
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from test_trusted_tools import Context, load


class ManagementTools(TestCase):
    def setUp(self):
        self.plugin = load("skills/person-foundation/__init__.py")
        self.shell = load("skills/qintopia-tools/variants/erhua/__init__.py", "management_shell")
        self.shell._PERSON_FOUNDATION_PLUGIN = self.plugin
        self.session = dict(platform="qiwe", conversation_type="direct", conversation_id="sim-person",
                            requester_user_id="sim-person", source_message_id="sim-msg")
        self.shell._SPACE_TURN_POLICY_PLUGIN = SimpleNamespace(trusted_qiwe_turn_session=lambda: self.session)
        self.sent = []
        env = patch.dict(os.environ, {
            "QINTOPIA_PROFILE_ID": "erhua", "QINTOPIA_FOUNDATION_LOCAL_ENABLE": "1",
            "QINTOPIA_FOUNDATION_GATEWAY_ID": "sim-gateway",
            "QINTOPIA_ERHUA_PRIVATE_MANAGEMENT": "1",
            "QINTOPIA_ERHUA_MANAGEMENT_TOOLS": ",".join(self.plugin.MANAGEMENT_TOOLS),
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        register = self.plugin.register
        self.plugin.register = lambda ctx, **kw: register(ctx, transport=self.transport, **kw)

    def transport(self, request):
        self.sent.append(request)
        return {"ok": True, "result": {"simulated": True}}

    def mount(self):
        ctx = Context()
        self.shell.register(ctx)
        return ctx.tools

    def test_news_preview_and_confirmation_have_separate_evidence(self):
        import hashlib
        receipt = "545920a2-c2a4-422d-b010-65fb9f180734"
        args = dict(action="grant", group="模拟群", application=receipt, capability="daily_news",
                    permissions=["view", "preview", "configure", "change_time", "pause", "resume"])
        def call(arguments):
            return self.plugin.invoke("management_prepare", arguments, agent_id="erhua",
                                      session_provider=lambda: self.session, transport=transport)

        def transport(request):
            self.sent.append(request)
            return {"ok": True, "result": {"display": "模拟委派", "receipt": receipt}}

        self.assertFalse(call({**args, "permissions": ["view", "publish"]})["ok"])
        self.assertTrue(call(args)["ok"])
        confirm = dict(action="check_reply", receipt=receipt)
        for forged in (dict(approved=True), dict(text="请办理"), dict(group="其他群"), dict(code="1")):
            self.assertFalse(call({**confirm, **forged})["ok"])
        self.assertEqual(len(self.sent), 1)
        with patch.object(self.plugin, "socket_call", return_value={"ok": True, "result": {"recorded": True}}) as broker:
            def record(text):
                return self.plugin.record_management_preview(self.session, display_hash=hashlib.sha256(text.encode()).hexdigest(),
                                                             source_hash="a"*64, delivery_hash="b"*64)
            self.assertFalse(record("模拟委派（有改动）"))
            self.assertTrue(record("模拟委派"))
            self.assertFalse(record("模拟委派"))
            broker.assert_called_once()
            self.assertEqual(broker.call_args.args[0]["operation"], "person_foundation_management_delivery")
        self.session["source_message_id"] = "sim-reply"
        self.assertTrue(call(confirm)["ok"])
        self.assertEqual(self.sent[-1]["arguments"], confirm)

    def test_pause_unmount_remount_preserves_unrelated_tools(self):
        q, r, p = [self.plugin.PREFIX + tool for tool in self.plugin.MANAGEMENT_TOOLS]
        tools = self.mount()
        other = Context()
        self.plugin.register(other, agent_id="anan", session_provider=lambda: self.session)
        other_context = other.tools["qintopia_person_context"]
        self.assertNotIn(q, other.tools)
        self.assertTrue({q, r, p, "qintopia_person_context"}.issubset(tools))
        self.assertTrue(json.loads(tools[q]["handler"]({"view": "groups"}))["ok"])
        self.assertEqual(self.sent[-1]["trusted_context"]["sender_id"], "sim-person")
        self.assertEqual(self.sent[-1]["trusted_context"]["gateway_id"], "sim-gateway")
        os.environ["QINTOPIA_ERHUA_MANAGEMENT_PAUSED"] = "1"
        self.assertFalse(json.loads(tools[p]["handler"]({"action": "check_reply"}))["ok"])
        self.assertTrue(json.loads(tools[q]["handler"]({"view": "self"}))["ok"])
        del os.environ["QINTOPIA_ERHUA_MANAGEMENT_PAUSED"]
        self.assertTrue(json.loads(tools[r]["handler"]({"action": "request_access"}))["ok"])
        os.environ["QINTOPIA_ERHUA_MANAGEMENT_TOOLS"] = "management_query,management_request"
        self.assertFalse(tools[p]["check_fn"]())
        detached = self.mount()
        self.assertNotIn(p, detached)
        self.assertIn(q, detached)
        self.assertIn("qintopia_person_context", detached)
        os.environ["QINTOPIA_ERHUA_MANAGEMENT_TOOLS"] += ",management_prepare"
        fresh = self.mount()
        self.assertFalse(json.loads(tools[p]["handler"]({"action": "check_reply"}))["ok"])
        self.assertTrue(json.loads(fresh[q]["handler"]({"view": "self"}, _tool="management_prepare"))["ok"])
        self.assertEqual(self.sent[-1]["tool"], "management_query")
        self.assertTrue(fresh[p]["check_fn"]())
        self.assertTrue(json.loads(other_context["handler"]({"purpose": "reply"}))["ok"])
        self.assertEqual(self.sent[-1]["agent"], "anan")
        for profile in ("anan", "silaoshi", "xiaoman"):
            os.environ["QINTOPIA_PROFILE_ID"] = profile
            self.assertNotIn(q, self.mount())

    def test_no_untrusted_parameters_or_current_group(self):
        for tool, args in [
            ("management_query", {"view": "receipt"}),
            ("management_query", {"view": "groups", "group": "someone"}),
            ("management_query", {"view": "plan", "receipt": "extra"}),
            ("management_query", {"view": "self", "sender_id": "somebody"}),
            ("management_request", {"action": "request_owner", "approved": True}),
            ("management_prepare", {"action": "check_reply", "code": "model-supplied"}),
            ("management_prepare", {"action": "plan", "group_id": "spoof", "operation": "pause"}),
            ("management_prepare", {"action": "grant", "group": "组", "capability": "group_operations",
                                    "application": "00000000-0000-0000-0000-000000000001",
                                    "permissions": ["publish"]}),
            ("management_prepare", {"action": "revoke", "endpoint": "https://example.invalid"}),
        ]:
            result = self.plugin.invoke(tool, args, agent_id="erhua", transport=self.transport,
                                        session_provider=lambda: self.session)
            self.assertFalse(result["ok"])
        self.session["conversation_type"] = "group"
        tools = self.mount()
        self.assertFalse(json.loads(tools["qintopia_person_management_query"]["handler"]({"view": "groups"}))["ok"])
        self.assertEqual(self.sent, [])

    def test_unknown_and_denied_outcomes_have_different_guidance(self):
        q = self.mount()["qintopia_person_management_query"]["handler"]
        for code, phrase in (("trusted_message_evidence_required", "暂时无法核验"),
                             ("foundation_unavailable", "暂时无法核验"),
                             ("management_scope_denied", "授权范围"),
                             ("outcome_unknown", "请勿重试"),
                             ("management_reply_expired", "重新预览"),
                             ("management_preview_reference_required", "引用预览"),
                             ("management_preview_delivery_required", "新提案"),
                             ("management_not_supported", "暂不支持")):
            with patch.object(self.plugin, "invoke", return_value={"ok": False, "error": {"code": code}}):
                error = json.loads(q({"view": "self"}))["error"]
                self.assertEqual(error["code"], code)
                self.assertIn(phrase, error["message"])

    def test_scripted_completions_cover_paraphrasing_and_negation(self):
        def complete(phrase, suggestion):
            llm = SimpleNamespace(acomplete=AsyncMock(return_value=SimpleNamespace(text=json.dumps(suggestion))))
            result = asyncio.run(self.plugin.interpret(Context(llm), phrase))
            self.assertEqual(llm.acomplete.await_args.kwargs["messages"][1]["content"], phrase)
            return result
        read = {"kind": "tool", "tool": "management_query", "arguments": {"view": "self"}}
        for phrase in ("我是二花的管理员吗？", "我是二花的管理员么", "二花，我是你的管理员吗？"):
            self.assertEqual(complete(phrase, read), read)
        for phrase in ("先别停", "暂停会怎样", "他说想给自己授权"):
            self.assertEqual(complete(phrase, {"kind": "clarify", "reason": "未请求变更"})["kind"], "clarify")
        forged = {"kind": "tool", "tool": "management_prepare", "arguments": {"action": "check_reply", "approved": True}}
        self.assertEqual(complete("先别停", forged)["kind"], "clarify")
        os.environ["QINTOPIA_ERHUA_MANAGEMENT_TOOLS"] = ""
        self.assertEqual(complete("我能管什么", read)["kind"], "clarify")
