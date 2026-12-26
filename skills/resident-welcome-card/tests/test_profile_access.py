import contextvars
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
from threading import Thread
import types
import unittest
from unittest.mock import Mock, patch

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE))
from service import PhotoTooLarge, WelcomeCardService
from welcome_host import Server, WelcomeHost
from workflow_client import submit
from support import MemoryLedger, MemoryProvider
from support import PNG


def plugin():
    spec = importlib.util.spec_from_file_location("welcome_tools_test", PACKAGE / "__init__.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ProfileAccessTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="wct-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.policy = self.root / "grants.json"
        self.socket = self.root / "wc.sock"
        self.credentials = {}
        self.grants = {}
        self.ref = "recExampleABC"
        self.target = "员工工作群"
        for who, targets in (("silaoshi", [self.target]), ("anan", [])):
            self.add_profile(who, dict(platform="wecom", chat_type="direct", sender_id="operator", chat_id="private"), targets)
        self.write_grants()
        self.provider = MemoryProvider()
        self.ledger = MemoryLedger()
        service = WelcomeCardService(self.ledger, self.provider, self.provider.render, self.provider,
                                     self.root / "spool", "example-v1")
        self.server = Server(self.socket, WelcomeHost(self.policy, service))
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.plugin = plugin()
        self.registry = {"existing_independent_tool": lambda _: "still available"}
        def register_tool(**tool):
            self.registry[tool["name"]] = tool["handler"]
        with patch.dict(os.environ, {"QINTOPIA_WELCOME_CARD_TOOL_ENABLE": "1"}):
            self.plugin.register(types.SimpleNamespace(register_tool=register_tool))
        self.turn = {"PROFILE": "silaoshi", "PLATFORM": "wecom", "CHAT_TYPE": "dm", "CHAT_ID": "private",
                     "USER_ID": "operator", "MESSAGE_ID": "incoming-message"}

    def stop_server(self):
        self.server.shutdown()
        self.thread.join(1)
        self.server.server_close()

    def add_profile(self, who, origin, targets):
        token = secrets.token_hex(32)
        path = self.root / (who + ".credential")
        path.write_text(token)
        path.chmod(0o600)
        self.credentials[who] = path
        self.grants[who] = {"peer_uid": os.geteuid(), "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                            "application_scope": "registered_applications" if who == "intake" else "assigned_work",
                            "delivery": "conditional" if who == "silaoshi" else "card_only",
                            "operators": [{**origin, "applications": [self.ref], "send_targets": targets}]}

    def write_grants(self):
        pending = self.policy.with_suffix(".tmp")
        pending.write_text(json.dumps({"profiles": self.grants}))
        pending.chmod(0o600)
        pending.replace(self.policy)

    def call(self, who, *, data=None, turn=None, use_credential=None):
        values = {**self.turn, "PROFILE": who, **(turn or {})}
        sc = types.SimpleNamespace(_VAR_MAP={})
        gateway = types.ModuleType("gateway")
        gateway.session_context = sc
        for name in values:
            key = "HERMES_SESSION_" + name
            sc._VAR_MAP[key] = contextvars.ContextVar(key)
        def invoke():
            for name, value in values.items():
                if value is not None:
                    sc._VAR_MAP["HERMES_SESSION_" + name].set(value)
            return json.loads(self.registry["qintopia_welcome_card"](data or {"application_ref": self.ref}))
        env = {"QINTOPIA_WELCOME_CARD_TOOL_ENABLE": "1", "QINTOPIA_WELCOME_CARD_SOCKET": str(self.socket),
               "QINTOPIA_WELCOME_CARD_SERVER_UID": str(os.geteuid()),
               "QINTOPIA_WELCOME_CARD_CREDENTIAL_FILE": str(self.credentials[use_credential or who])}
        with patch.dict(os.environ, env), patch.dict(sys.modules, {"gateway": gateway}):
            return contextvars.Context().run(invoke)

    def test_two_profiles_share_one_artifact_independently_revoke_and_restore(self):
        first = self.call("silaoshi")["result"]
        self.assertEqual(self.call("anan")["result"], first)
        self.assertEqual(self.provider.appends, 1)
        for disabled, active in (("anan", "silaoshi"), ("silaoshi", "anan")):
            saved = self.grants.pop(disabled)
            self.write_grants()
            self.assertEqual(self.call(disabled)["error"], "not_authorized")
            self.assertEqual(self.call(active)["result"], first)
            self.assertEqual(self.registry["existing_independent_tool"]({}), "still available")
            self.grants[disabled] = saved
            self.write_grants()
            self.assertEqual(self.call(disabled)["result"], first)
        self.assertEqual(self.provider.appends, 1)
        self.assertEqual(self.provider.sends, [])

    def manual_operators(self, rule):
        for binding in self.grants.values():
            binding["delivery"] = "conditional"
            origin = binding["operators"][0]
            origin.update(manual_delivery=rule, send_targets=[self.target])
            if rule == "requested_media":
                origin.update(chat_type="group", chat_id="approved-group")
        self.write_grants()
        self.provider.manual_route = lambda target: rule if target == self.target else None
        return {"application_ref": self.ref, "mode": "send_if_allowed", "target": self.target}

    def test_manual_bundle_uses_source_message_three_separate_receipts_and_shared_reuse(self):
        send = self.manual_operators("operations")
        for unrelated in (None, "暂时不要做欢迎卡", "请给recDifferent做欢迎卡"):
            self.ledger.message = unrelated
            self.assertFalse(self.call("silaoshi", data=send)["ok"])
        self.assertFalse(self.provider.sends)
        self.ledger.message = "请给recExampleABC做一张欢迎卡"
        first = self.call("silaoshi", data=send)["result"]
        self.assertEqual(first["delivery_status"], "sent")
        self.assertEqual(self.call("anan", data=send)["result"], first)
        self.assertEqual(self.provider.sent_items, ["模拟申请通知", PNG, "模拟原欢迎语"])
        self.assertEqual(self.provider.uploads, 1)

    def test_manual_archive_requires_the_current_subject_and_honors_no_send(self):
        send = self.manual_operators("operations")
        for unrelated in (None, "会议结束了", "请归档recDifferent的欢迎卡"):
            self.ledger.message = unrelated
            self.assertFalse(self.call("silaoshi")["ok"])
        self.assertEqual(self.provider.uploads, 0)
        self.ledger.message = "请给recExampleABC做一张欢迎卡，不要发群"
        first = self.call("silaoshi", data=send)["result"]
        self.assertEqual(first["delivery_status"], "not_requested")
        for instruction in ("请只制作recExampleABC的欢迎卡", "请归档recExampleABC的欢迎卡", "请只做张recExampleABC的欢迎卡"):
            self.ledger.message = instruction
            self.assertEqual(self.call("anan", data=send)["result"], first)
        self.ledger.message = "请给recExampleABC做一张欢迎卡"
        self.assertEqual(self.call("anan")["result"], first)
        self.assertEqual(self.provider.appends, 1)
        self.assertEqual(self.provider.sends, [])

    def test_native_wecom_requires_own_text_from_the_same_current_message(self):
        send = self.manual_operators("operations")
        source = types.SimpleNamespace(platform="wecom", chat_type="dm", chat_id="private",
                                       user_id="operator", is_bot=False, profile="silaoshi")
        text = "请给recExampleABC做一张欢迎卡"
        body = {"msgtype": "text", "from": {"userid": "operator"}, "text": {"content": text}, "msgid": "incoming-message",
                "chatid": "private"}
        event = types.SimpleNamespace(source=source, text=text, raw_message={"body": body}, message_id="incoming-message",
                                      timestamp=datetime.now(timezone.utc), internal=False, allow_gateway_control=True)
        body["text"]["content"] = "收到"
        self.plugin.observe_wecom(event)
        self.assertFalse(self.call("silaoshi", data=send)["ok"])
        body["text"]["content"] = text
        self.plugin.observe_wecom(event)
        self.assertFalse(self.call("anan", data=send)["ok"])
        self.assertFalse(self.call("silaoshi", data=send, turn={"MESSAGE_ID":"different"})["ok"])
        self.assertEqual(self.call("silaoshi", data=send)["result"]["delivery_status"], "sent")
        self.assertEqual(self.provider.sent_items, ["模拟申请通知", PNG, "模拟原欢迎语"])

    def test_manual_no_consent_only_internal_notice_and_unknown_first_receipt_stops(self):
        send = self.manual_operators("operations")
        self.ledger.message = "制作欢迎卡 recExampleABC"
        self.ledger.deliveries["notice"] = "unknown"
        self.assertEqual(self.call("silaoshi", data=send)["result"]["delivery_status"], "unknown")
        self.assertEqual(self.provider.sends, [])
        self.provider.consent = False
        self.ledger.deliveries.clear()
        previous = self.provider.uploads
        result = self.call("anan", data=send)["result"]
        self.assertEqual(result, {"card_status": "not_requested", "delivery_status": "sent"})
        self.assertEqual(self.provider.sent_items, ["模拟申请通知"])
        self.assertEqual(self.provider.uploads, previous)

    def test_oversize_photo_returns_private_tool_feedback_without_group_delivery(self):
        request = self.manual_operators("requested_media")
        group = {"CHAT_TYPE": "group", "CHAT_ID": "approved-group"}
        self.ledger.message = "请发我recExampleABC的照片"
        expected = {"ok": False, "error": "photo_too_large", "message": "原照片超过 10 MiB，本次已停止发送。"}
        with patch.object(self.provider, "source_photo", side_effect=PhotoTooLarge()):
            for profile in ("silaoshi", "anan"):
                self.assertEqual(self.call(profile, data=request, turn=group), expected)
        self.assertEqual(self.ledger.deliveries, {})
        # A size change at the last pre-send check is also a confirmed non-delivery.
        with patch.object(type(self.provider), "__call__", side_effect=PhotoTooLarge()):
            self.assertEqual(self.call("silaoshi", data=request, turn=group), expected)
        self.assertEqual(self.ledger.deliveries, {"photo": "not_sent"})
        self.assertEqual(self.provider.sends, [])
        self.assertEqual(self.provider.uploads, 0)

    def test_requesting_original_photo_or_card_stays_in_origin_group(self):
        send = self.manual_operators("requested_media")
        group = {"CHAT_TYPE": "group", "CHAT_ID": "approved-group"}
        self.ledger.message = "请发我recExampleABC的照片"
        self.assertFalse(self.call("anan", data=send, turn={"CHAT_TYPE": "group", "CHAT_ID": "other"})["ok"])
        self.assertEqual(self.call("anan", data=send, turn=group)["result"], {"card_status":"not_requested","delivery_status":"sent"})
        self.assertEqual(self.provider.uploads, 0)
        self.assertEqual(self.provider.sent_items, [b"original simulated photo"])
        self.ledger.message = "请发我recExampleABC的卡片"
        self.assertEqual(self.call("silaoshi", data=send, turn=group)["result"]["delivery_status"], "sent")
        self.assertEqual(self.provider.sent_items, [b"original simulated photo", PNG])
        self.provider.consent = False
        self.assertFalse(self.call("silaoshi", data=send, turn=group)["ok"])
        self.assertEqual(self.provider.appends, 1)
        self.assertEqual(self.provider.sends, ["photo", "image"])

    def test_send_target_can_be_revoked_during_a_call_without_removing_render(self):
        command = {"application_ref": self.ref, "mode": "send_if_allowed", "target": self.target}
        self.assertEqual(self.call("anan", data=command)["result"]["delivery_status"], "not_authorized")
        def revoke():
            self.grants["silaoshi"]["operators"][0]["send_targets"] = []
            self.write_grants()
        self.ledger.after_begin_send = revoke
        self.assertEqual(self.call("silaoshi", data=command)["result"]["delivery_status"], "not_authorized")
        self.assertEqual(self.provider.sends, [])
        self.assertEqual(self.call("silaoshi")["result"]["card_status"], "stored")
        self.grants["silaoshi"]["operators"][0]["send_targets"] = [self.target]
        self.write_grants()
        self.ledger.after_begin_send = lambda: None
        self.assertEqual(self.call("silaoshi", data=command)["result"]["delivery_status"], "sent")
        self.assertEqual(self.provider.sends, ["image", "text"])

    def test_assignment_and_capability_guard_ignore_broader_operator_allowlist(self):
        self.grants["anan"]["operators"][0].update(applications=["*"], send_targets=[self.target])
        self.write_grants()
        self.assertEqual(self.call("anan", data={"application_ref": "recNeighbor"})["error"], "not_authorized")
        self.assertEqual(self.provider.appends, 0)
        send = {"application_ref": self.ref, "mode": "send_if_allowed", "target": self.target}
        self.assertEqual(self.call("anan", data=send)["result"]["delivery_status"], "not_authorized")
        self.assertEqual(self.provider.sends, [])
        self.ledger.assignments.remove(("anan", self.ref))
        self.assertEqual(self.call("anan")["error"], "not_authorized")
        self.assertTrue(self.call("silaoshi")["ok"])

    def test_first_cohort_rendered_caps_and_profile_schema(self):
        for who in ("anan", "silaoshi"):
            source = self.root / (who + "-subjects.json")
            subs = {key: self.grants[who][key] for key in ("peer_uid", "token_sha256", "operators")}
            subs["server_uid"] = os.geteuid() or 10001
            subs["peer_uid"] = os.geteuid() or 10002
            subs["operators"] = [dict(rule, send_targets=[self.target], manual_delivery="operations") for rule in subs["operators"]]
            source.write_text(json.dumps(subs))
            source.chmod(0o600)
            dest = self.root / who
            cmd = [sys.executable, "-B", str(PACKAGE / "render_profile.py"), "--profile", who,
                   "--subjects", str(source), "--output-dir", str(dest)]
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
            grant = json.loads((dest / "grant.json").read_text())["profiles"][who]
            self.assertEqual((grant["application_scope"], grant["delivery"]), ("assigned_work", "conditional"))
            self.assertEqual(grant["operators"][0]["send_targets"], [self.target])
            context = {"platform": "wecom", "chat_type": "direct", "chat_id": "private",
                       "sender_id": "operator", "message_id": "simulated-single-request"}
            authorize = self.plugin.access.ProfileGrant(
                dest / "grant.json", subs["peer_uid"], who, self.credentials[who].read_text(), context,
                lambda owner, record, **_: (owner, record) in self.ledger.assignments,
            )
            self.assertEqual(authorize(self.ref, self.target), (who, {"scope": "assigned_work", "owner": who}))
            with self.assertRaises(PermissionError):
                authorize(self.ref, "unregistered-group")
            self.assertIn("/profiles/" + who + "/credential", (dest / "gateway.conf").read_text())
            self.assertEqual((dest / "grant.json").stat().st_mode & 0o777, 0o600)
            with patch.dict(os.environ, {"QINTOPIA_WELCOME_CARD_TOOL_ENABLE": "1", "QINTOPIA_WELCOME_CARD_DELIVERY": grant["delivery"]}):
                tools = []
                self.plugin.register(types.SimpleNamespace(register_tool=lambda **kwargs: tools.append(kwargs)))
                fields = set(tools[0]["schema"]["parameters"]["properties"])
                self.assertEqual(fields, {"application_ref", "mode", "target"})

    def test_existing_card_only_gateway_keeps_its_narrower_scope(self):
        with patch.dict(os.environ, {"QINTOPIA_WELCOME_CARD_TOOL_ENABLE": "1", "QINTOPIA_WELCOME_CARD_DELIVERY": "card_only"}):
            tools = []
            self.plugin.register(types.SimpleNamespace(register_tool=lambda **kwargs: tools.append(kwargs)))
            self.assertEqual(set(tools[0]["schema"]["parameters"]["properties"]), {"application_ref"})
            result = json.loads(self.plugin.handle({"application_ref": self.ref, "mode": "send_if_allowed", "target": self.target}))
            self.assertEqual(result["error"], "not_authorized")

    def test_wrong_operator_scope_credential_or_untrusted_arguments(self):
        self.assertFalse(self.call("anan", use_credential="silaoshi")["ok"])
        self.assertFalse(self.call("anan", turn={"USER_ID": "stranger"})["ok"])
        self.assertFalse(self.call("anan", turn={"MESSAGE_ID": None})["ok"])
        self.assertFalse(self.call("anan", turn={"CHAT_ID": "another-chat"})["ok"])
        self.assertFalse(self.call("anan", data={"application_ref": "recOther"})["ok"])
        self.assertFalse(self.call("anan", data={"application_ref": self.ref, "agent": "silaoshi"})["ok"])
        self.assertFalse(self.call("anan", data={"application_ref": self.ref, "authorization":
                                  {"scope": "registered_applications", "record": self.ref}})["ok"])
        self.assertEqual(self.provider.appends, 0)
        self.grants["anan"]["peer_uid"] += 1
        self.write_grants()
        self.assertFalse(self.call("anan")["ok"])

    def test_duplicate_or_exposed_credential_fails_closed(self):
        digest = self.grants["anan"]["token_sha256"]
        self.grants["anan"]["token_sha256"] = self.grants["silaoshi"]["token_sha256"]
        self.write_grants()
        self.assertFalse(self.call("silaoshi")["ok"])
        self.assertFalse(self.call("anan", use_credential="silaoshi")["ok"])
        self.grants["anan"]["token_sha256"] = digest
        self.write_grants()
        self.credentials["anan"].chmod(0o644)
        self.assertFalse(self.call("anan")["ok"])
        self.assertEqual(self.provider.appends, 0)
        self.assertTrue(self.call("silaoshi")["ok"])

    def intake_config(self, scope, owner=None):
        self.add_profile("intake", dict(platform="workflow", chat_type="task", sender_id="runner", chat_id="application_intake"), [])
        self.grants["intake"]["application_scope"] = scope
        if owner:
            self.grants["intake"]["assignment_profile"] = owner
        self.write_grants()
        return {"source": "application_intake", "runner": "runner", "identity": "intake",
                "socket": str(self.socket), "server_uid": os.geteuid(), "credential_file": self.credentials["intake"]}

    def test_automatic_internal_cutover_notice_only_and_reuse(self):
        config = self.intake_config("assigned_work", "silaoshi")
        config.update(mode="send_if_allowed", target="internal-auto")
        self.grants["intake"]["delivery"] = "conditional"
        self.grants["intake"]["operators"][0].update(automatic=True, send_targets=["internal-auto"])
        self.write_grants()
        self.provider.internal_routes = {"internal-auto": 1800000000000}
        self.provider.manual_route = lambda target: "automatic"
        self.provider.created_after = Mock(return_value=False)
        event = "intake:" + "1"*64
        with patch.dict(os.environ, {"QINTOPIA_INTERNAL_CARD_ENABLE":"0"}):
            self.assertEqual(submit(config, self.ref, event)["error"], "not_authorized")
        active = patch.dict(os.environ, {"QINTOPIA_INTERNAL_CARD_ENABLE":"1"})
        active.start()
        self.addCleanup(active.stop)
        rule = self.grants["intake"]["operators"][0]
        rule.update(automatic=False, manual_delivery="automatic")
        self.write_grants()
        self.assertEqual(submit(config, self.ref, event)["error"], "not_authorized")
        rule.pop("manual_delivery")
        rule["automatic"] = True
        self.write_grants()
        self.assertEqual(submit(config, self.ref, event)["error"], "before_cutover")
        self.assertFalse(self.provider.sends)
        self.provider.created_after.return_value = True
        self.assertEqual(submit(config, self.ref, "wrong")["error"], "not_authorized")
        for _ in range(2):
            self.assertEqual(submit(config, self.ref, event)["result"]["delivery_status"], "sent")
        self.assertEqual(self.provider.sent_items, ["模拟申请通知", PNG, "模拟原欢迎语"])
        self.assertEqual(self.provider.uploads, 1)
        self.ledger.deliveries.clear()
        self.provider.consent = False
        self.assertEqual(submit(config, self.ref, event)["result"], {"delivery_status":"sent","card_status":"not_requested"})
        self.assertEqual(self.provider.sent_items[3:], ["模拟申请通知"])
        self.assertEqual(self.provider.uploads, 1)

    def named_request(self, rule, subject="模拟小林"):
        send = self.manual_operators(rule)
        group = rule == "requested_media"
        chat = "approved-group" if group else "private"
        turn = {"CHAT_TYPE": "group", "CHAT_ID": chat} if group else {}
        send["application_ref"] = "name:" + subject
        self.provider.internal_routes = {self.target: None}
        self.provider.resolve_subject = Mock(return_value=self.ref)
        self.provider.matches_subject = lambda name, ref: name == subject and ref == self.ref
        source = types.SimpleNamespace(platform="wecom", chat_type="group" if group else "dm", chat_id=chat,
                                       user_id="operator", is_bot=False, profile="silaoshi")

        def request(text, *, data=send):
            body = {"msgtype": "text", "chattype": "group" if group else "direct", "from": {"userid": "operator"},
                    "text": {"content": "@德艺双馨四老师 " + text if group else text},
                    "msgid": "incoming-message", "chatid": chat}
            self.plugin.observe_wecom(types.SimpleNamespace(source=source, text=text, raw_message={"body":body},
                message_id="incoming-message", timestamp=datetime.now(timezone.utc), internal=False, allow_gateway_control=True))
            return self.call("silaoshi", data=data, turn=turn)
        return request

    def test_native_group_named_request_is_bound_to_actual_subject(self):
        request = self.named_request("requested_media")
        self.assertFalse(request("帮我做一下啊 模拟小王的小卡片")["ok"])
        self.assertFalse(request("先不要做模拟小林的小卡片")["ok"])
        self.assertFalse(request("昨天已经给模拟小林做了欢迎卡。")["ok"])
        self.assertFalse(request("请发我大模拟小林的卡片")["ok"])
        self.assertFalse(request("请发我模拟小林的照片和卡片")["ok"])
        self.provider.resolve_subject.assert_not_called()
        self.assertEqual(self.provider.sends, [])
        self.provider.resolve_subject.return_value = None
        self.assertEqual(request("帮我做一下啊 模拟小林的小卡片")["error"], "unique_application_required")
        self.provider.resolve_subject.return_value = self.ref
        self.assertEqual(request("帮我做一下啊 模拟小林的小卡片")["result"]["delivery_status"], "sent")
        self.assertEqual(self.provider.sent_items, [PNG])

    def test_named_operations_archive_despite_send_mode(self):
        request = self.named_request("operations")
        for text in ("请只给模拟小林做一张欢迎卡", "请仅为模拟小林制作欢迎卡", "请保存模拟小林的欢迎卡",
                     "请给模拟小林做一张欢迎卡，不要发群", "请只制作模拟小林的欢迎卡",
                     "请给模拟小林重做一张欢迎卡，先别发群", "请只重做模拟小林的欢迎卡"):
            with self.subTest(text=text):
                result = request(text)["result"]
                self.assertEqual((result["card_status"], result["delivery_status"]), ("stored", "not_requested"))
        self.assertEqual(self.provider.appends, 1)
        self.assertEqual(self.provider.sends, [])
        self.assertEqual(self.ledger.deliveries, {})

    def test_named_operations_require_one_directive_before_directory_lookup(self):
        request = self.named_request("operations")
        for text in ("昨天已经给模拟小林做了欢迎卡。", "请给大模拟小林做一张欢迎卡", "请给模拟小林和小王做欢迎卡",
                     "如果明天入住就给模拟小林做欢迎卡", "请给模拟小林做欢迎卡吗？", "请发我模拟小林的卡片"):
            with self.subTest(text=text):
                self.assertFalse(request(text)["ok"])
        self.provider.resolve_subject.assert_not_called()
        self.assertEqual(self.provider.uploads, 0)
        self.assertEqual(self.provider.sends, [])

    def test_named_operations_and_record_share_delivery_and_receipts(self):
        request = self.named_request("operations")
        text = "请给模拟小林做一张欢迎卡"
        first = request(text)["result"]
        self.assertEqual(first["delivery_status"], "sent")
        replay = {"application_ref": self.ref, "mode": "send_if_allowed", "target": self.target}
        self.assertEqual(request(text, data=replay)["result"], first)
        self.assertEqual(self.provider.sent_items, ["模拟申请通知", PNG, "模拟原欢迎语"])
        self.assertEqual(self.provider.uploads, 1)

    def test_surname_zhang_is_not_a_card_classifier(self):
        request = self.named_request("operations", "张小林")
        text = "请制作张小林的欢迎卡"
        shortened = {"application_ref": "name:小林", "mode": "send_if_allowed", "target": self.target}
        self.assertFalse(request(text, data=shortened)["ok"])
        self.provider.resolve_subject.assert_not_called()
        self.assertEqual(request(text)["result"]["delivery_status"], "sent")
        self.provider.resolve_subject.assert_called_once_with("张小林")
        self.assertEqual(self.provider.sent_items, ["模拟申请通知", PNG, "模拟原欢迎语"])

    def test_named_group_photo_request_never_creates_a_card(self):
        request = self.named_request("requested_media")
        result = request("请发我模拟小林的照片")["result"]
        self.assertEqual(result, {"card_status": "not_requested", "delivery_status": "sent"})
        self.assertEqual(self.provider.sent_items, [b"original simulated photo"])
        self.assertEqual(self.provider.uploads, 0)

    def test_named_request_cannot_fall_back_to_general_grant_during_lookup(self):
        request = self.named_request("operations")

        def revoke(subject):
            self.grants["silaoshi"]["operators"][0].pop("manual_delivery")
            self.write_grants()
            return self.ref

        self.provider.resolve_subject.side_effect = revoke
        self.assertFalse(request("请只给模拟小林做欢迎卡", data={"application_ref": "name:模拟小林"})["ok"])
        self.assertEqual(self.provider.uploads, 0)
        self.assertEqual(self.provider.sends, [])

    def test_delegated_intake_keeps_its_identity_and_uses_the_current_assignment(self):
        config = self.intake_config("assigned_work", "silaoshi")
        self.ledger.step = Mock(wraps=self.ledger.step)
        automatic = submit(config, self.ref, "simulated-event")
        self.assertTrue(automatic["ok"])
        for call in self.ledger.step.call_args_list:
            if call.args == ("profile_assignment",):
                self.assertEqual(call.kwargs, {"profile": "silaoshi", "record": self.ref})
            else:
                self.assertEqual(call.kwargs["profile"], "intake")
                self.assertEqual(call.kwargs["authorization"], {"scope": "assigned_work", "owner": "silaoshi"})
        self.assertEqual(automatic["result"], self.call("silaoshi")["result"])
        self.ledger.assignments.remove(("silaoshi", self.ref))
        self.assertEqual(submit(config, self.ref, "simulated-revoked")["error"], "not_authorized")
        self.assertEqual(self.call("silaoshi")["error"], "not_authorized")
        self.assertTrue(self.call("anan")["ok"])
        self.assertEqual(self.provider.appends, 1)
        self.assertEqual(self.provider.sends, [])

    def test_delegated_assignment_ends_during_source_read_before_opening_card_work(self):
        config = self.intake_config("assigned_work", "silaoshi")
        original_read = self.provider.read
        def end_assignment(record):
            source = original_read(record)
            self.ledger.assignments.remove(("silaoshi", record))
            return source
        self.provider.read = Mock(side_effect=end_assignment)
        self.ledger.step = Mock(wraps=self.ledger.step)
        self.assertEqual(submit(config, self.ref, "simulated-ended-during-read")["error"], "not_authorized")
        self.provider.read.assert_called_once_with(self.ref)
        self.assertEqual({c.args for c in self.ledger.step.call_args_list}, {("profile_assignment",)})
        self.assertEqual(self.provider.appends, 0)

    def test_registered_grant_requires_the_exact_record_and_does_not_replace_personal_assignments(self):
        config = self.intake_config("registered_applications")
        self.ledger.assignments.clear()
        self.ledger.step = Mock(wraps=self.ledger.step)
        self.assertTrue(submit(config, self.ref, "simulated-registered")["ok"])
        for call in self.ledger.step.call_args_list:
            self.assertEqual(call.kwargs["profile"], "intake")
            self.assertEqual(call.kwargs["authorization"], {"scope": "registered_applications", "record": self.ref})
        self.grants["intake"]["operators"][0]["applications"] = ["*"]
        self.grants["anan"]["application_scope"] = "registered_applications"
        self.grants["silaoshi"]["assignment_profile"] = "anan"
        self.ledger.assignments.add(("anan", self.ref))
        self.write_grants()
        self.assertEqual(submit(config, self.ref, "simulated-wildcard")["error"], "not_authorized")
        self.assertEqual(self.call("anan")["error"], "not_authorized")
        self.assertEqual(self.call("silaoshi")["error"], "not_authorized")

    def test_rebinding_workflow_in_flight_releases_only_the_original_upload_claim(self):
        config = self.intake_config("registered_applications")
        original_step = self.ledger.step
        def rebind(operation, **args):
            result = original_step(operation, **args)
            if operation == "begin_upload":
                self.grants["intake"].update(application_scope="assigned_work", assignment_profile="silaoshi")
                self.write_grants()
            return result
        self.ledger.step = Mock(side_effect=rebind)
        self.assertEqual(submit(config, self.ref, "simulated-rebound")["error"], "not_authorized")
        cancelled, = [c.kwargs for c in self.ledger.step.call_args_list if c.args == ("cancel_unstarted_upload",)]
        self.assertEqual(cancelled["profile"], "intake")
        self.assertEqual(cancelled["authorization"], {"scope": "registered_applications", "record": self.ref})
        self.assertEqual(self.ledger.status, "prepared")
        self.assertEqual(self.provider.appends, 0)
        self.ledger.step = original_step
        self.assertTrue(submit(config, self.ref, "simulated-new-binding")["ok"])

    def test_delegated_send_records_receipt_even_if_owner_changes_during_delivery(self):
        config = self.intake_config("assigned_work", "silaoshi")
        self.grants["intake"]["delivery"] = "conditional"
        self.grants["intake"]["operators"][0]["send_targets"] = [self.target]
        self.write_grants()
        config.update(mode="send_if_allowed", target=self.target)
        def sent(target, part, content, attempt):
            receipt = self.provider(target, part, content, attempt)
            self.grants["intake"]["assignment_profile"] = "anan"
            self.write_grants()
            return receipt
        sender = Mock(side_effect=sent)
        sender.target_binding = self.provider.target_binding
        self.server.host.service.sender = sender
        self.ledger.step = Mock(wraps=self.ledger.step)
        self.assertEqual(submit(config, self.ref, "simulated-reassigned")["error"], "not_authorized")
        finish, = [c.kwargs for c in self.ledger.step.call_args_list if c.args == ("finish_send",)]
        self.assertEqual(finish["profile"], "intake")
        self.assertEqual(finish["authorization"], {"scope": "assigned_work", "owner": "silaoshi"})
        self.assertEqual(finish["outcome"], "sent")
        self.assertEqual(self.provider.sends, ["image"])


if __name__ == "__main__":
    unittest.main()
