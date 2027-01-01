import base64
from collections import deque
from contextvars import ContextVar
import errno
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import patch
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from arrival_access import ArrivalError, Grant, arguments, request_host, socket_directory
from arrival_host import ArrivalHost, Server
from arrival_service import ArrivalService, compose

CASE = str(UUID(int=1))
TARGET = str(UUID(int=2))
ARTIFACT = str(UUID(int=3))
ATTEMPT = str(UUID(int=4))
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+BhcAAAAAASUVORK5CYII=")
TOKEN = "simulated-attachment"
TURN = {"platform": "qiwe", "chat_type": "group", "chat_id": "simulated-group-1", "sender_id": "simulated-steward", "message_id": "simulated-message"}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def context(parts=None, card=False):
    return {"case_ref": CASE, "profile": "erhua", "record": "recArrivalA", "building": "一栋", "target": TARGET,
            "namespace": "simulated-qiwe", "conversation": TURN["chat_id"], "arrival_date": "2026-12-03",
            "field_hash": "1" * 64, "resource_sha256": "2" * 64, "basis_hash": "3" * 64,
            "parts": parts or {}, "card": {"artifact": ARTIFACT, "digest": digest(PNG), "token_hash": digest(TOKEN.encode())} if card else None}


class ScriptedLedger:
    def __init__(self, responses):
        self.responses = deque(responses)
        self.calls = []

    def step(self, operation, **data):
        expected, reply = self.responses.popleft()
        if operation != expected:
            raise AssertionError((operation, expected))
        self.calls.append((operation, data))
        return reply


class Source:
    def __init__(self):
        self.material = {"花名": "小禾", "自我介绍": "喜欢散步，希望认识新朋友。", "兴趣爱好是": "阅读"}
        self.consent = True
        self.png = PNG
        self.attachments = []

    def arrival_attachments(self, record):
        return "模拟原卡列", self.attachments

    def arrival_material(self, record, *, formal=False, card_name=None):
        assert card_name in (None, "模拟原卡列")
        assert record == "recArrivalA"
        data = {"consent": self.consent, "field_hash": "1" * 64, "resource_sha256": "2" * 64, "material": dict(self.material)}
        if self.consent:
            data["attachment_hashes"] = sorted(self.attachments)
        if self.consent and formal:
            data["verification_fields"] = {"nickname": self.material["花名"], "name": "模拟登记名",
                                           "phone": "13800138000", "consent": True}
        return data

    def reconcile(self, record, expected, output, token_hash):
        assert record == "recArrivalA" and expected == digest(PNG) and token_hash == digest(TOKEN.encode())
        output.write_bytes(self.png)
        return TOKEN

    def render(self, *_):
        raise AssertionError("arrival must never render")

    def source_photo(self, *_):
        raise AssertionError("arrival must never send original photos")


class Sender:
    def __init__(self):
        self.calls = []
        self.after = lambda: None
        self.fail = False

    def target_binding(self, target, profile):
        return ("simulated-qiwe", TURN["chat_id"]) if target == TARGET and profile == "erhua" else None

    def manual_route(self, _):
        return None

    def __call__(self, target, part, content, attempt):
        self.calls.append((target, part, content if isinstance(content, str) else content.read_bytes(), attempt))
        self.after()
        if self.fail:
            raise TimeoutError("simulated acknowledgement loss")
        return "simulated-receipt-" + attempt


class ServiceTests(unittest.TestCase):
    def test_only_explicit_public_name_can_replace_empty_alias(self):
        data = {"姓名": "登记名", "获准公开姓名": "模拟住客"}
        for alias, expected in [("小禾", "小禾"), ("", "模拟住客"), ("微信12345678", "一位新伙伴")]:
            text = compose({**data, "花名": alias}, "2026-12-03")
            self.assertTrue(text.startswith(expected))
            self.assertNotIn("登记名", text)
        self.assertNotIn("模拟住客", compose(data, "2026-12-03"))


    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.provider, self.sender = Source(), Sender()

    def service(self, responses):
        if responses[0][1].get("card"):
            self.provider.attachments = [digest(TOKEN.encode())]
        ledger = ScriptedLedger(responses)
        return ArrivalService(ledger, self.provider, self.sender, self.temp.name), ledger

    class BackgroundGrant:
        worker = True

        def operator_route(self, sender):
            return None

        def __call__(self, building=None, target=None, *, formal=False, conversation=None):
            if building is not None:
                assert building == "一栋" and target == TARGET and conversation == TURN["chat_id"]
            return "erhua"

    grant = BackgroundGrant()

    def test_only_sealed_copy_can_finish_a_partial_pair(self):
        for phase in ("preview", "formal"):
            with self.subTest(phase=phase):
                template = "{name}{arrival}，见面一起聊聊吧！"
                if phase == "preview":
                    template += "{about}"
                message = ("小禾预计于2026年12月3日入住，见面一起聊聊吧！喜欢散步，希望认识新朋友。 阅读"
                           if phase == "preview" else "小禾已经入住，见面一起聊聊吧！")
                current = dict(context(), phase=phase, writing={"sample": template})
                expected = digest(message.encode())
                service, ledger = self.service([("save_draft", {"hash": expected})])
                source = service.source(current)
                with patch.object(self.sender, "draft", create=True, return_value=template) as model:
                    self.assertEqual(service.prepare_copy(current, self.grant, source), message)
                    self.assertEqual(ledger.calls[0][1]["content_hash"], expected)
                    current["parts"] = {"image": "sent"}
                    current["writing"] = {"template": template, "hash": expected}
                    self.assertEqual(service.prepare_copy(current, self.grant, source), message)
                    source["material"]["花名"] = "另一位"
                    with self.assertRaisesRegex(ArrivalError, "source_changed"):
                        service.prepare_copy(current, self.grant, source)
                    model.assert_called_once_with(TARGET, phase, template, phase == "preview")
                self.assertEqual(len(ledger.calls), 1)
                self.assertEqual(self.sender.calls, [])

    def test_slow_preparation_rechecks_the_original_pair_before_claim(self):
        for change in ("none", "basis", "approval", "attachment", "still_stale", "lost_reply"):
            with self.subTest(change=change):
                provider, sender = Source(), Sender()
                provider.attachments = [digest(TOKEN.encode())]
                state = dict(context(card=True), phase="formal")
                age = 0
                reads, attempts, claims = [], [], []
                material, reconcile = provider.arrival_material, provider.reconcile

                def row(*args, **kwargs):
                    nonlocal age
                    if len(reads) == 1:
                        age += 12
                    return material(*args, **kwargs)

                def image(*args):
                    nonlocal age
                    age += 12
                    return reconcile(*args)

                def step(operation, **data):
                    nonlocal age
                    if operation == "context":
                        return state
                    if operation == "refresh_route":
                        return state
                    if operation == "refresh":
                        reads.append(age)
                        age = 0
                        if len(reads) == 2 and change == "basis":
                            return {"refreshed": True, "basis_hash": "8"*64}
                        if len(reads) == 2 and change == "attachment":
                            provider.attachments = []
                        return {"refreshed": True, "basis_hash": state["basis_hash"]}
                    if operation == "prepare_formal":
                        age += 8
                        changed = len(reads) > 1 and change == "approval"
                        return {"status": "ready", "proof_hash": ("2" if changed else "1")*64, "text": "欢迎 小禾"}
                    if operation == "begin":
                        attempts.append(data["part"])
                        if change == "lost_reply":
                            raise ArrivalError("ledger_unavailable")
                        if age > 60 or change == "still_stale":
                            raise ArrivalError("pms_refresh_required")
                        claims.append(data["part"])
                        state["parts"][data["part"]] = "sending"
                        return {"status": "started", "attempt": str(UUID(int=len(claims)))}
                    if operation == "verify_formal":
                        return {"verified": True}
                    self.assertEqual(operation, "finish")
                    state["parts"][data["part"]] = data["outcome"]
                    return {"status": data["outcome"]}

                provider.arrival_material, provider.reconcile = row, image
                worker = ArrivalService(types.SimpleNamespace(step=step), provider, sender, self.temp.name, refresh_stale=True)
                if change == "none":
                    self.assertEqual(worker.process(CASE, self.grant)["status"], "complete")
                    self.assertEqual((claims, [call[1] for call in sender.calls]), (["image", "text"], ["image", "text"]))
                else:
                    with self.assertRaises(ArrivalError):
                        worker.process(CASE, self.grant)
                    self.assertEqual((sender.calls, claims), ([], []))
                self.assertEqual(reads, [0] if change == "lost_reply" else [0, 68])
                self.assertEqual(attempts.count("image"), 2 if change in ("none", "still_stale") else 1)

    def test_no_card_sends_only_date_and_public_text(self):
        c = context()
        service, ledger = self.service([("context", c), ("context", c), ("context", c),
            ("begin", {"status": "started", "attempt": ATTEMPT}),
            ("context", context({"text": "sending"})), ("finish", {"status": "sent"})])
        result = service.process(CASE, self.grant)
        self.assertEqual(result["status"], "awaiting_card")
        self.assertEqual([call[1] for call in self.sender.calls], ["text"])
        self.assertIn("预计于2026年12月3日入住", self.sender.calls[0][2])
        self.assertNotIn("已入住", self.sender.calls[0][2])
        self.assertFalse(ledger.responses)

    def test_card_first_then_text(self):
        c = context(card=True)
        service, ledger = self.service([("context", c), ("context", c),
            ("begin", {"status": "started", "attempt": ATTEMPT}), ("context", context({"image": "sending"}, True)),
            ("finish", {"status": "sent"}), ("context", context({"image": "sent"}, True)),
            ("begin", {"status": "started", "attempt": ATTEMPT}), ("context", context({"image": "sent", "text": "sending"}, True)),
            ("finish", {"status": "sent"})])
        self.assertEqual(service.process(CASE, self.grant)["status"], "complete")
        self.assertEqual([x[1] for x in self.sender.calls], ["image", "text"])
        self.assertEqual(self.sender.calls[0][2], PNG)
        self.assertFalse(ledger.responses)

    def test_late_card_sends_no_duplicate_text(self):
        c = context({"text": "sent"}, True)
        service, ledger = self.service([("context", c), ("context", c),
            ("begin", {"status": "started", "attempt": ATTEMPT}),
            ("context", context({"text": "sent", "image": "sending"}, True)), ("finish", {"status": "sent"})])
        self.assertEqual(service.process(CASE, self.grant)["status"], "complete")
        self.assertEqual([x[1] for x in self.sender.calls], ["image"])
        self.assertFalse(ledger.responses)

    def test_conflicting_formal_image_receipt_stops_the_text(self):
        state = dict(context(card=True), phase="formal")
        sending = dict(state, parts={"image": "sending"})
        ready = {"status": "ready", "proof_hash": "1"*64, "text": "欢迎 小禾"}
        worker, ledger = self.service([("context", state), ("prepare_formal", ready), ("context", state),
            ("begin", {"status": "started", "attempt": ATTEMPT}), ("context", sending),
            ("prepare_formal", ready), ("verify_formal", {"verified": True}), ("finish", {"status": "unknown"})])
        result = worker.process(CASE, self.grant)
        self.assertEqual(result, {"phase": "formal", "status": "unknown", "parts": {"image": "unknown"}})
        self.assertEqual([c[1] for c in self.sender.calls], ["image"])
        self.assertEqual(ledger.calls[-1][1]["receipt"], digest(("simulated-receipt-" + ATTEMPT).encode()))
        self.assertFalse(ledger.responses)

    def test_completed_or_unknown_never_calls_provider_again(self):
        for parts, expected in (({"text": "sent", "image": "sent"}, "complete"), ({"text": "sending"}, "unknown"), ({"image": "unknown"}, "unknown")):
            with self.subTest(parts=parts):
                service, ledger = self.service([("context", context(parts, True))])
                with patch.object(self.provider, "arrival_material", side_effect=AssertionError("unnecessary read")):
                    self.assertEqual(service.process(CASE, self.grant)["status"], expected)
                self.assertFalse(ledger.responses)
        self.assertFalse(self.sender.calls)

    def test_uncertain_image_stops_before_text(self):
        c = context(card=True)
        self.sender.fail = True
        service, ledger = self.service([("context", c), ("context", c),
            ("begin", {"status": "started", "attempt": ATTEMPT}), ("context", context({"image": "sending"}, True)),
            ("finish", {"status": "unknown"})])
        self.assertEqual(service.process(CASE, self.grant)["status"], "unknown")
        self.assertEqual(len(self.sender.calls), 1)
        self.assertEqual(ledger.calls[-1][1]["outcome"], "unknown")

    def test_unknown_or_unreadable_attachment_is_never_treated_as_empty(self):
        for situation in ("unknown", "unreadable", "ambiguous", "stale_material"):
            c = context(card=situation in ("ambiguous", "stale_material"))
            service, ledger = self.service([("context", c)])
            if situation == "stale_material":
                c["card"]["material"] = "a" * 64
            values = self.provider.attachments + [digest(TOKEN.encode())] if situation != "stale_material" else self.provider.attachments
            failure = OSError() if situation == "unreadable" else None
            with patch.object(self.provider, "arrival_attachments", return_value=("模拟原卡列", values), side_effect=failure):
                with self.assertRaises(ArrivalError):
                    service.process(CASE, self.grant)
            self.assertEqual([op for op, _ in ledger.calls], ["context"])
        self.assertFalse(self.sender.calls)

    def test_formal_waits_for_card_and_for_both_approvals(self):
        for has_card, alias in ((False, ""), (True, "微信123456789"), (True, "")):
            self.provider.material.update({"花名": alias, "姓名": "模拟登记名"})
            c = {**context(card=has_card), "phase": "formal"}
            calls = [("context", c)]
            if has_card:
                calls.append(("prepare_formal", {"status": "awaiting_approval"}))
            service, ledger = self.service(calls)
            result = service.process(CASE, self.grant)
            self.assertEqual(result["status"], "awaiting_approval" if has_card else "awaiting_card")
            self.assertEqual(set(result), {"phase", "status", "parts"})
            if has_card:
                self.assertEqual(ledger.calls[-1][1]["display_name"], "新伙伴")
            self.assertFalse(ledger.responses)
        self.assertFalse(self.sender.calls)

    def test_changed_card_bytes_do_not_send(self):
        self.provider.png = PNG + b"changed"
        c = context(card=True)
        service, ledger = self.service([("context", c), ("context", c)])
        with self.assertRaisesRegex(ArrivalError, "card_readback_required"):
            service.process(CASE, self.grant)
        self.assertFalse(self.sender.calls)
        self.assertFalse(ledger.responses)

    def test_revoked_consent_does_not_degrade_to_public_text(self):
        self.provider.consent = False
        service, ledger = self.service([("context", context())])
        self.provider.arrival_attachments = lambda _: self.fail("initial consent required before attachment read")
        with self.assertRaisesRegex(ArrivalError, "source_changed"):
            service.process(CASE, self.grant)
        self.assertFalse(self.sender.calls)
        self.assertFalse(ledger.responses)

    def test_pre_send_revalidation_releases_only_unstarted_attempt(self):
        c = context(card=True)
        changed = context({"image": "sending"}, True)
        changed["basis_hash"] = "4" * 64
        service, ledger = self.service([("context", c), ("context", c),
            ("begin", {"status": "started", "attempt": ATTEMPT}), ("context", changed), ("finish", {"status": "prepared"})])
        with self.assertRaisesRegex(ArrivalError, "source_changed"):
            service.process(CASE, self.grant)
        self.assertFalse(self.sender.calls)
        self.assertEqual(ledger.calls[-1][1]["outcome"], "not_sent")

    def test_private_fields_and_contact_details_are_omitted(self):
        text = compose({"花名": "小禾", "手机号码": "13800138000", "内部备注": "secret",
                        "自我介绍": "联系我13800138000", "专业|职业": "证件123456789",
                        "兴趣爱好是": "阅读", "你的家乡": "https://private.invalid", "申请日期": "1999-01-01"}, "2026-12-03")
        self.assertIn("小禾预计于2026年12月3日入住", text)
        self.assertIn("兴趣爱好：阅读", text)
        for secret in ("secret", "13800138000", "123456789", "private.invalid", "1999"):
            self.assertNotIn(secret, text)
        self.assertIn("一位新伙伴", compose({}, "2026-12-03"))
        private = compose({"花名": "微信123456789", "姓名": "模拟登记名"}, "2026-12-03")
        self.assertIn("一位新伙伴", private)
        self.assertNotIn("模拟登记名", private)
        for raw in ({"姓名": "模拟登记名"}, {"花名": "", "姓名": "模拟登记名"}):
            self.assertEqual(compose(raw, "2026-12-03"), compose({}, "2026-12-03"))
        with self.assertRaises(ValueError):
            compose({}, "2026-02-31")


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.grants_path = self.root / "grants.json"
        self.token = "a" * 64
        self.other_token = "b" * 64
        self.credential = self.root / "erhua-token"
        self.credential.write_text(self.token)
        self.credential.chmod(0o600)
        self.config = {"profiles": {p: {"capability": "resident_arrival.forward", "enabled": True, "worker_enabled": True,
            "peer_uid": os.geteuid(), "token_sha256": digest(t.encode()), "operators": [TURN], "routes": {"一栋": TARGET}}
            for p, t in (("erhua", self.token), ("silaoshi", self.other_token))}}
        self.save()

    def save(self):
        self.grants_path.write_text(json.dumps(self.config))
        self.grants_path.chmod(0o600)

    def test_slow_manual_preview_and_formal_pair_share_one_tool_request(self):
        self.config["profiles"]["erhua"]["formal_routes"] = {"一栋": TARGET}
        self.save()
        provider, sender = Source(), Sender()
        provider.attachments = [digest(TOKEN.encode())]
        stages = {"preview": dict(context({"text": "sent"}, True), phase="preview", formal_due=True),
                  "formal": dict(context(card=True), phase="formal")}
        attempts = []

        def step(operation, **data):
            phase = data.get("phase") or "preview"
            current = stages[phase]
            if operation == "context":
                return current
            if operation == "prepare_formal":
                return {"status": "ready", "proof_hash": "1"*64, "text": "欢迎 小禾"}
            if operation == "verify_formal":
                return {"verified": True}
            if operation == "begin":
                attempts.append((phase, data["part"]))
                current["parts"][data["part"]] = "sending"
                return {"status": "started", "attempt": str(UUID(int=len(attempts)))}
            self.assertEqual(operation, "finish")
            current["parts"][data["part"]] = data["outcome"]
            return {"status": data["outcome"]}

        # Scale the time window and both slow deliveries together. Each
        # image takes a little over half the old whole-request timeout.
        window = 0.6
        def delayed():
            if sender.calls[-1][1] == "image":
                threading.Event().wait(window * 0.55)
        sender.after = delayed
        service = ArrivalService(types.SimpleNamespace(step=step), provider, sender, self.root)
        path = self.root / "slow.sock"
        with Server(path, ArrivalHost(self.grants_path, service)) as server:
            thread = threading.Thread(target=server.handle_request, daemon=True)
            thread.start()
            try:
                with patch("arrival_access.HOST_SECONDS", window):
                    response = request_host({"case_ref": CASE}, "erhua", TURN, socket_path=str(path),
                                            server_uid=os.geteuid(), credential_file=self.credential)
            finally:
                thread.join(5)
        self.assertEqual(response, {"ok": True, "result": {"phase": "formal", "status": "complete",
                                                         "parts": {"image": "sent", "text": "sent"}}})
        self.assertEqual(attempts, [("preview", "image"), ("formal", "image"), ("formal", "text")])
        self.assertEqual([c[1] for c in sender.calls], ["image", "image", "text"])

    def test_formal_worker_claim_after_preview_finish_keeps_manual_receipt(self):
        before = dict(context({"text": "sent"}, True), phase="preview", formal_due=True)
        for both in (False, True):
            with self.subTest(formal_grant=both):
                if both:
                    self.config["profiles"]["erhua"]["formal_routes"] = {"一栋": TARGET}
                    self.save()
                grant = Grant(self.grants_path, "erhua", os.geteuid(), self.token, TURN)
                provider, sender = Source(), Sender()
                provider.attachments = [digest(TOKEN.encode())]
                claimed = False

                def step(operation, **data):
                    nonlocal claimed
                    if claimed:
                        if operation == "context" and data["phase"] == "formal":
                            return dict(context({"image": "sending"}, True), phase="formal")
                        raise ArrivalError("arrival_phase_conflict")
                    if operation == "context":
                        return before
                    if operation == "begin":
                        return {"status": "started", "attempt": ATTEMPT}
                    self.assertEqual((operation, data["attempt"], data["outcome"]), ("finish", ATTEMPT, "sent"))
                    claimed = True
                    return {"status": "sent"}
                ledger = types.SimpleNamespace(step=step)
                result = ArrivalService(ledger, provider, sender, self.root).process(CASE, grant)
                self.assertEqual(result, {"phase": "preview", "status": "complete",
                                          "parts": {"image": "sent", "text": "sent"}})
                self.assertTrue(claimed)
                self.assertEqual([x[1] for x in sender.calls], ["image"])

    def test_confirmed_supplement_is_visible_when_formal_identity_is_ambiguous(self):
        before = dict(context({"text": "sent"}, True), phase="preview", formal_due=True)
        self.config["profiles"]["erhua"]["formal_routes"] = {"一栋": TARGET}
        self.save()
        grant = Grant(self.grants_path, "erhua", os.geteuid(), self.token, TURN)
        for lookup in ("initial", "stale", "fresh"):
            with self.subTest(lookup=lookup):
                provider, sender = Source(), Sender()
                provider.attachments = [digest(TOKEN.encode())]

                def step(operation, **data):
                    if data.get("phase") == "formal":
                        self.assertEqual(operation, "context")
                        if lookup == "initial":
                            raise ArrivalError("current_target_membership_required")
                        if lookup == "stale":
                            raise ArrivalError("pms_refresh_required")
                        return dict(context(card=True), phase="formal")
                    if operation == "context":
                        return before
                    if operation == "begin":
                        return {"status": "started", "attempt": ATTEMPT}
                    self.assertEqual((operation, data["outcome"]), ("finish", "sent"))
                    return {"status": "sent"}

                def observe(case, actor, phase):
                    if phase == "formal":
                        raise ArrivalError("current_target_membership_required")
                    return before

                service = ArrivalService(types.SimpleNamespace(step=step), provider, sender, self.root, refresh_stale=True)
                with patch.object(service, "reobserve", side_effect=observe):
                    result = service.process(CASE, grant)
                self.assertEqual(result, {"phase": "preview", "status": "complete", "formal_status": "membership_pending",
                                          "parts": {"text": "sent", "image": "sent"}})
                self.assertEqual([x[1] for x in sender.calls], ["image"])

    def test_late_preview_cannot_replace_a_formal_unknown_or_worker_denial(self):
        before = dict(context({"text": "sent"}, True), phase="preview", formal_due=True)
        uncertain = dict(context({"image": "unknown"}, True), phase="formal")
        for worker in (True, False):
            with self.subTest(worker=worker):
                ledger = ScriptedLedger([("context", before), ("context", before),
                    ("begin", {"status": "started", "attempt": ATTEMPT}),
                    ("context", context({"text": "sent", "image": "sending"}, True)),
                    ("finish", {"status": "sent"}),
                    ("context", uncertain)])
                provider, sender = Source(), Sender()
                provider.attachments = [digest(TOKEN.encode())]
                service = ArrivalService(ledger, provider, sender, self.root)
                if worker:
                    grant = Grant(self.grants_path, "erhua", worker=True)
                    with self.assertRaises(PermissionError):
                        service.process(CASE, grant)
                else:
                    self.config["profiles"]["erhua"]["formal_routes"] = {"一栋": TARGET}
                    self.save()
                    grant = Grant(self.grants_path, "erhua", os.geteuid(), self.token, TURN)
                    self.assertEqual(service.process(CASE, grant),
                                     {"phase": "formal", "status": "unknown", "parts": {"image": "unknown"}})
                self.assertEqual([x[1] for x in sender.calls], ["image"])
                self.assertFalse(ledger.responses)

    def test_scoped_profile_revocation_and_other_profile_survives(self):
        grant = Grant(self.grants_path, "erhua", os.geteuid(), self.token, TURN)
        other = Grant(self.grants_path, "silaoshi", os.geteuid(), self.other_token, TURN)
        worker = Grant(self.grants_path, "erhua", worker=True)
        self.assertEqual(grant("一栋", TARGET, conversation=TURN["chat_id"]), "erhua")
        with self.assertRaises(PermissionError):
            grant("一栋", TARGET, conversation="other-group")
        with self.assertRaises(PermissionError):
            grant("二栋", TARGET)
        self.config["profiles"]["erhua"]["enabled"] = False
        self.save()
        for callback in (grant, worker):
            with self.assertRaises(PermissionError):
                callback()
        self.assertEqual(other(), "silaoshi")
        self.config["profiles"]["erhua"]["enabled"] = True
        self.save()
        self.assertEqual(grant(), "erhua")
        self.assertEqual(worker(), "erhua")

    def test_denied_first_building_does_not_skip_second(self):
        second_case = str(UUID(int=5))
        first = {**context(), "target": str(UUID(int=6))}
        second = {**context(), "building": "二栋", "case_ref": second_case}
        entry = self.config["profiles"]["erhua"]
        entry["routes"] = {"二栋": TARGET}
        self.save()
        ledger = ScriptedLedger([("pending", {"cases": [CASE, second_case]}), ("context", first),
            ("context", second), ("context", second), ("context", second),
            ("begin", {"status": "started", "attempt": ATTEMPT}),
            ("context", {**second, "parts": {"text": "sending"}}), ("finish", {"status": "sent"})])
        sender = Sender()
        host = ArrivalHost(self.grants_path, ArrivalService(ledger, Source(), sender, self.root))
        result = host.once(Grant(self.grants_path, "erhua", worker=True))
        self.assertEqual(result, [{"case_ref": CASE, "status": "not_authorized"},
                                  {"case_ref": second_case, "status": "awaiting_card"}])
        self.assertEqual([(target, part) for target, part, *_ in sender.calls], [(TARGET, "text")])
        self.assertFalse(ledger.responses)

    def test_worker_revoked_during_batch_stops_remaining_cases(self):
        cases = [CASE, str(UUID(int=5))]
        ledger = ScriptedLedger([('pending', {'cases': cases})])
        attempted = []

        def process(case, grant):
            attempted.append(case)
            self.config['profiles']['erhua']['worker_enabled'] = False
            self.save()
            grant('一栋', TARGET)
            self.fail('revoked worker must not proceed')

        host = ArrivalHost(self.grants_path, types.SimpleNamespace(ledger=ledger, process=process))
        self.assertEqual(host.once(Grant(self.grants_path, 'erhua', worker=True)),
                         [{'case_ref': CASE, 'status': 'not_authorized'}])
        self.assertEqual(attempted, [CASE])

    def test_tick_identity_is_separate_and_revocable(self):
        service = types.SimpleNamespace(ledger=ScriptedLedger([('pending', {'cases': []})]))
        host = ArrivalHost(self.grants_path, service)
        uid, token = os.geteuid(), 'd' * 64
        req = {'version': 1, 'operation': 'tick', 'profile': 'erhua', 'token': token}
        self.assertFalse(host.invoke(req, uid)['ok'])
        entry = self.config['profiles']['erhua']
        entry.update(scheduler_uid=uid, scheduler_token_sha256=digest(token.encode()))
        self.save()
        for value, caller in ((req, uid + 1), ({**req, 'profile': 'silaoshi'}, uid), ({**req, 'token': self.token}, uid), ({**req, 'target': TARGET}, uid)):
            self.assertFalse(host.invoke(value, caller)['ok'])
        self.assertEqual(host.invoke(req, uid), {'ok': True, 'result': {'counts': {}}})
        entry['worker_enabled'] = False
        self.save()
        self.assertFalse(host.invoke(req, uid)['ok'])
        self.assertEqual(len(service.ledger.calls), 1)

    def test_scheduler_rotation_stops_active_tick(self):
        uid, token = os.geteuid(), 'd' * 64
        entry = self.config['profiles']['erhua']
        entry.update(scheduler_uid=uid, scheduler_token_sha256=digest(token.encode()))
        self.save()
        attempted = []

        def process(case, grant):
            attempted.append(case)
            entry['scheduler_token_sha256'] = digest(b'replacement')
            self.save()
            grant('一栋', TARGET)
            self.fail('rotated scheduler reached send')

        ledger = ScriptedLedger([('pending', {'cases': [CASE, str(UUID(int=5))]})])
        host = ArrivalHost(self.grants_path, types.SimpleNamespace(ledger=ledger, process=process))
        reply = host.invoke({'version': 1, 'operation': 'tick', 'profile': 'erhua', 'token': token}, uid)
        self.assertEqual(reply, {'ok': False, 'error': 'not_authorized'})
        self.assertEqual(attempted, [CASE])

    def test_forged_profile_token_and_model_destinations_rejected(self):
        with self.assertRaises(PermissionError):
            Grant(self.grants_path, "silaoshi", os.geteuid(), self.token, TURN)()
        for extra in ("profile", "target", "text", "artifact", "path", "url", "phase", "chat_id", "receipt", "approved", "operator_route", "archive_selection"):
            with self.assertRaises(ValueError):
                arguments({"case_ref": CASE, extra: "caller-selected"})

    def test_other_group_blocked_before_refresh_even_with_both_routes(self):
        other = str(UUID(int=22))
        self.config["profiles"]["erhua"]["routes"]["二栋"] = other
        self.save()
        sender = Sender()
        sender.target_binding = lambda target, profile: ("simulated-qiwe", "other-group" if target == other else TURN["chat_id"])
        ledger = ScriptedLedger([("context", {**context(), "conversation": "other-group",
            "building": "二栋", "target": other})])
        service = ArrivalService(ledger, Source(), sender, self.root, refresh_stale=True)
        host = ArrivalHost(self.grants_path, service)
        envelope = {"version": 1, "profile": "erhua", "turn": TURN,
                    "arguments": {"case_ref": CASE}, "token": self.token}
        with patch.object(service.provider, "arrival_material") as read:
            self.assertEqual(host.invoke(envelope, os.geteuid()), {"ok": False, "error": "not_authorized"})
            read.assert_not_called()
        self.assertEqual([name for name, _ in ledger.calls], ["context"])
        self.assertEqual(sender.calls, [])
        # The ledger must see the operator's bound destination before it
        # can report the other building's missing identity or ambiguous card.
        scoped = {"target": TARGET, "building": "一栋", "namespace": "simulated-qiwe", "conversation": TURN["chat_id"]}
        def unavailable(operation, **data):
            self.assertEqual(operation, "context")
            if data.get("operator_route") != scoped:
                raise ArrivalError("card_version_ambiguous")
            raise ArrivalError("case_or_route_not_ready")
        with patch.object(ledger, "step", side_effect=unavailable) as query:
            self.assertEqual(host.invoke(envelope, os.geteuid()), {"ok": False, "error": "not_authorized"})
            self.assertEqual(query.call_args.kwargs["operator_route"], scoped)
        self.assertFalse(sender.calls)

    def test_untrusted_host_cannot_claim_complete_or_supply_instructions(self):
        sent = {"image": "sent", "text": "sent"}
        valid = {"phase": "formal", "status": "complete", "parts": sent}
        pending = dict(valid, phase="preview", formal_status="membership_pending")
        with patch("arrival_access.host_frame", return_value={"ok": True, "result": pending}):
            reply = request_host({"case_ref": CASE}, "erhua", TURN, socket_path="unused",
                                 server_uid=os.geteuid(), credential_file=self.credential)
            self.assertEqual(reply["result"], pending)
        for result in ({"status": "complete", "parts": sent}, dict(valid, phase="other"),
                       dict(pending, phase="formal"), dict(pending, formal_status="complete"),
                       dict(pending, parts={"text": "sent"}, status="awaiting_card"),
                       dict(valid, parts={"image": "sent"}), dict(valid, parts={**sent, "text": "unknown"}),
                       dict(valid, instructions="post again"), dict(valid, status="pending"),
                       {"phase": "preview", "status": "awaiting_approval", "parts": {}}):
            with self.subTest(result=result), patch("arrival_access.host_frame",
                    return_value={"ok": True, "result": result}) as transport:
                with self.assertRaisesRegex(ValueError, "host_result_unconfirmed"):
                    request_host({"case_ref": CASE}, "erhua", TURN, socket_path="unused",
                                 server_uid=os.geteuid(), credential_file=self.credential)
                transport.assert_called_once()

    def test_host_recovers_own_dead_listener_but_not_an_active_one(self):
        path = self.root / "host.sock"
        with socket.socket(socket.AF_UNIX) as previous:
            previous.bind(str(path))
            previous.listen()
        residual = path.lstat()
        # No stale inference when another bind is in progress or the probe
        # is inconclusive (for instance, a full accept queue).
        with socket_directory(path), self.assertRaises(BlockingIOError):
            Server(path, None)
        with patch.object(socket.socket, "connect_ex", return_value=errno.EAGAIN), self.assertRaises(OSError):
            Server(path, None)
        link = self.root / "alias.sock"
        link.symlink_to(path)
        with self.assertRaises(OSError):
            Server(link, None)
        self.assertTrue(link.is_symlink())
        self.assertTrue(os.path.samestat(residual, path.lstat()))
        with Server(path, None):
            original = path.lstat()
            with self.assertRaises(OSError):
                Server(path, None)
            self.assertTrue(os.path.samestat(original, path.lstat()))
        self.assertFalse(path.exists())

    def test_same_profile_mount_unmount_remount_through_socket(self):
        spec = importlib.util.spec_from_file_location("arrival_plugin_test", ROOT / "__init__.py")
        plugin = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(plugin)
        c = context({"text": "sent", "image": "sent"}, True)
        ledger = ScriptedLedger([("context", c), ("context", c)])
        service = ArrivalService(ledger, Source(), Sender(), self.root)
        host = ArrivalHost(self.grants_path, service)
        socket_path = self.root / "arrival.sock"
        server = Server(socket_path, host)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join()))
        variables = {"HERMES_SESSION_" + key: ContextVar(key) for key in ("PROFILE", "PLATFORM", "CHAT_TYPE", "CHAT_ID", "USER_ID", "MESSAGE_ID")}
        for key, value in {"PROFILE": "erhua", "PLATFORM": "qiwe", "CHAT_TYPE": "group", "CHAT_ID": TURN["chat_id"],
                           "USER_ID": TURN["sender_id"], "MESSAGE_ID": TURN["message_id"]}.items():
            variables["HERMES_SESSION_" + key].set(value)
        gateway = types.ModuleType("gateway")
        gateway.session_context = types.SimpleNamespace(_VAR_MAP=variables)
        class Registry:
            def __init__(self):
                self.tools = {"unrelated_tool": lambda: "still available"}
            def register_tool(self, **kwargs):
                self.tools[kwargs["name"]] = kwargs["handler"]
        env = {"QINTOPIA_RESIDENT_ARRIVAL_TOOL_ENABLE": "1", "QINTOPIA_RESIDENT_ARRIVAL_SOCKET": str(socket_path),
               "QINTOPIA_RESIDENT_ARRIVAL_SERVER_UID": str(os.geteuid()), "QINTOPIA_RESIDENT_ARRIVAL_CREDENTIAL_FILE": str(self.credential)}
        with patch.dict(os.environ, env), patch.dict(sys.modules, {"gateway": gateway}):
            first = Registry()
            plugin.register(first)
            self.assertIn("qintopia_resident_arrival", first.tools)
            tool = first.tools["qintopia_resident_arrival"]
            # These are proposed arguments from a simulated plan. No natural
            # language parsing or keyword trigger is under test.
            for invalid in ({}, {"case_ref": "小禾"}, {"case_ref": [CASE]}, {"case_ref": CASE, "phase": "formal"},
                            {"case_ref": CASE, "display_name": "模拟群昵称"}, {"case_ref": CASE, "verification_fields": {}},
                            {"case_ref": CASE, "chat_id": TURN["chat_id"]}, {"case_ref": CASE, "approved": True}):
                self.assertEqual(json.loads(tool(invalid)), {"ok": False, "error": "invalid_arguments"})
            self.assertFalse(ledger.calls)
            first_result = json.loads(tool({"case_ref": CASE}))
            self.assertTrue(first_result.get("ok"), first_result)
            self.assertEqual(first_result["result"], {
                "phase": "preview", "status": "complete", "parts": {"image": "sent", "text": "sent"}})
            variables["HERMES_SESSION_MESSAGE_ID"].set("another-simulated-turn")
            variables["HERMES_SESSION_USER_ID"].set("same-name-different-operator")
            self.assertEqual(json.loads(tool({"case_ref": CASE})), {"ok": False, "error": "not_authorized"})
            self.assertEqual(len(ledger.calls), 1)
            variables["HERMES_SESSION_USER_ID"].set(TURN["sender_id"])
            os.environ["QINTOPIA_RESIDENT_ARRIVAL_TOOL_ENABLE"] = "0"
            self.config["profiles"]["erhua"]["enabled"] = False
            self.save()
            second = Registry()
            plugin.register(second)
            self.assertNotIn("qintopia_resident_arrival", second.tools)
            self.assertEqual(second.tools["unrelated_tool"](), "still available")
            self.assertEqual(json.loads(plugin.handle({"case_ref": CASE}))["error"], "tool_disabled")
            bypass = request_host({"case_ref": CASE}, "erhua", TURN, socket_path=str(socket_path), server_uid=os.geteuid(), credential_file=self.credential)
            self.assertEqual(bypass["error"], "not_authorized")
            self.config["profiles"]["erhua"]["enabled"] = True
            self.save()
            os.environ["QINTOPIA_RESIDENT_ARRIVAL_TOOL_ENABLE"] = "1"
            third = Registry()
            plugin.register(third)
            self.assertEqual(json.loads(third.tools["qintopia_resident_arrival"]({"case_ref": CASE}))["result"]["status"], "complete")
        self.assertFalse(service.sender.calls)
        self.assertFalse(ledger.responses)


if __name__ == "__main__":
    unittest.main()
