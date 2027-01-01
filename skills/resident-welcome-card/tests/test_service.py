import concurrent.futures
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE))
from service import WelcomeCardService, WelcomeError
from support import MemoryLedger, MemoryProvider


class ServiceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.spool = Path(temp.name).resolve()
        self.provider = MemoryProvider()
        self.ledger = MemoryLedger()
        self.render = Mock(wraps=self.provider.render)
        self.service = WelcomeCardService(self.ledger, self.provider, self.render, self.provider,
                                          self.spool, "fixture-v1")

    def run_card(self, who="silaoshi", send=False):
        return self.service.process("recFixture", "send_if_allowed" if send else "card_only",
                                    "room" if send else None, lambda *_: (who, {"scope": "assigned_work", "owner": who}))

    def test_internal_verified_receipt_uses_original_attempt_without_releasing_old_card(self):
        record = "recFixture"
        source = self.provider.read(record)
        args = {"profile": "silaoshi", "record": record, "internal_only": True,
                "resource": source["resource_sha256"], "material": source["revision"],
                "field_hash": source["intake_field_hash"], "template": "fixture-v1"}
        original = self.ledger.step
        attempts = []
        def step(operation, **data):
            result = original(operation, **data)
            if operation == "begin_upload":
                attempts.append(result["attempt"])
            if operation == "finish_upload":
                self.assertEqual(attempts, [data["attempt"]])
                self.assertEqual(data["attachment"], "simulated-attachment")
                result["historical"] = True
            return result
        self.ledger.step = step
        with self.assertRaisesRegex(WelcomeError, "source_changed"):
            self.service.card(args, source, self.spool / "verified.png", lambda *_: None)
        self.assertEqual((self.provider.uploads, self.provider.appends, self.ledger.status), (1, 1, "registered"))
        self.assertFalse(self.provider.sends)

    def test_photo_changes_during_final_attachment_read_retire_the_original_attempt(self):
        source = self.provider.read("recFixture")
        args = {"profile": "silaoshi", "record": "recFixture", "internal_only": True,
                "resource": source["resource_sha256"], "material": source["revision"],
                "field_hash": source["intake_field_hash"], "template": "fixture-v1"}
        reconcile = self.provider.reconcile
        def change_photo(*params):
            found = reconcile(*params)
            if found:
                self.provider.read = Mock(return_value={**source, "revision": "4" * 64})
            return found
        self.provider.reconcile = change_photo
        self.ledger.step = Mock(wraps=self.ledger.step)
        with self.assertRaisesRegex(WelcomeError, "source_changed"):
            self.service.card(args, source, self.spool / "verified.png", lambda *_: None)
        finishes = [c.kwargs for c in self.ledger.step.call_args_list if c.args == ("finish_upload",)]
        self.assertEqual(len(finishes), 1)
        self.assertTrue(finishes[0]["receipt_only"])
        self.assertTrue(finishes[0]["attempt"])
        self.assertEqual(finishes[0]["material"], source["revision"])
        self.assertEqual((self.provider.uploads, self.provider.appends, self.provider.sends), (1, 1, []))

    def test_pre_upgrade_attempt_only_reconciles_the_submitted_original(self):
        self.recover_submitted(internal=True)

    def test_shared_attempt_after_photo_change_only_settles_the_submitted_original(self):
        self.recover_submitted(internal=False)

    def recover_submitted(self, internal):
        record = "recFixture"
        source = self.provider.read(record)
        args = {"profile": "silaoshi", "record": record, "internal_only": internal,
                "resource": source["resource_sha256"], "material": source["revision"],
                "field_hash": source["intake_field_hash"], "template": "fixture-v1"}
        original = self.ledger.step
        claims = []
        receipts = []
        def step(operation, **data):
            if operation == "finish_upload":
                if not receipts:
                    receipts.append(claims[0])
                    raise TimeoutError
                receipts.append(data["attempt"])
                self.assertEqual(data["field_hash"], "1"*64)
                self.assertEqual(data["material"], "1"*64)
                self.assertEqual(data["template"], "fixture-v1")
                self.assertTrue(data["receipt_only"])
            result = original(operation, **data)
            if operation == "begin_upload":
                claims.append(result["attempt"])
            if operation == "open" and claims:
                result.update(receipt_only=True, attempt=claims[0], receipt_field_hash="1"*64,
                              receipt_material="1"*64, receipt_template_hash=hashlib.sha256(b"fixture-v1").hexdigest())
            if operation == "finish_upload":
                result["historical"] = True
            return result
        self.ledger.step = step
        def run():
            self.service.card(args, source, self.spool / "verified.png", lambda *_: None)
        with self.assertRaises(TimeoutError):
            run()
        self.service = WelcomeCardService(self.ledger, self.provider, self.render, self.provider, self.spool, "fixture-v2")
        source = dict(source, revision="4"*64)
        self.provider.read = Mock(return_value=source)
        args.update(material=source["revision"], template="fixture-v2")
        saved = self.provider.images
        self.provider.images = {}
        with self.assertRaisesRegex(WelcomeError, "attachment_needs_review"):
            run()
        self.provider.images = saved
        with self.assertRaisesRegex(WelcomeError, "source_changed"):
            run()
        self.assertEqual(receipts, claims * 2)
        self.assertEqual((args["material"], args["template"]), ("4"*64, "fixture-v2"))
        self.assertEqual((self.provider.uploads, self.provider.appends, self.ledger.status), (1, 1, "registered"))
        self.assertFalse(list(self.spool.glob("*.media.json")))
        self.assertFalse(self.provider.sends)

    def test_two_workers_one_upload_same_verified_artifact(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.run_card, ["silaoshi", "anan"]))
        self.assertEqual(results[0], results[1])
        self.assertEqual(self.provider.appends, 1)
        self.assertEqual(self.render.call_count, 1)
        self.assertFalse(list(self.spool.glob("*.png")))
        self.assertEqual(self.provider.sends, [])

    def test_lost_append_reply_resolves_from_bytes_at_original_field(self):
        append = self.provider.attach_media
        def lost_reply(*args):
            append(*args)
            raise TimeoutError()
        self.provider.attach_media = lost_reply
        self.assertEqual(self.run_card()["card_status"], "stored")
        self.assertEqual(self.provider.appends, 1)
        self.assertFalse(list(self.spool.glob("*.png")))

    def test_permission_denied_after_upload_resumes_same_material_after_restart(self):
        attach = self.provider.attach_media
        self.provider.attach_media = Mock(side_effect=WelcomeError("attachment_permission_required"))
        with self.assertRaisesRegex(WelcomeError, "attachment_permission_required"):
            self.run_card()
        receipt, = self.spool.glob("*.media.json")
        self.assertEqual(receipt.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(receipt.read_bytes())["state"], "ready")
        self.service = WelcomeCardService(self.ledger, self.provider, self.render, self.provider, self.spool, "fixture-v1")
        self.provider.attach_media = attach
        self.assertEqual(self.run_card("anan")["card_status"], "stored")
        self.assertEqual((self.provider.uploads, self.provider.appends), (1, 1))
        self.assertFalse(receipt.exists())
        self.assertFalse(list(self.spool.glob("*.png")))

    def test_lost_media_reply_and_legacy_upload_never_reupload(self):
        upload = self.provider.upload_media
        def lost(*args):
            upload(*args)
            raise TimeoutError
        self.provider.upload_media = lost
        with self.assertRaisesRegex(WelcomeError, "upload_unconfirmed"):
            self.run_card()
        with self.assertRaisesRegex(WelcomeError, "attachment_needs_review"):
            self.run_card("anan")
        self.assertEqual((self.provider.uploads, self.provider.appends), (1, 0))
        self.assertFalse(list(self.spool.glob("*.media.json")))

    def test_revocation_between_upload_and_attach_and_mismatched_receipt(self):
        upload = self.provider.upload_media
        def revoke(*args):
            token = upload(*args)
            self.provider.read = Mock(return_value={"consent": False})
            return token
        read = self.provider.read
        self.provider.upload_media = revoke
        with self.assertRaisesRegex(WelcomeError, "consent_required"):
            self.run_card()
        self.assertEqual((self.provider.uploads, self.provider.appends), (1, 0))
        self.provider.read = read
        receipt, = self.spool.glob("*.media.json")
        original = json.loads(receipt.read_bytes())
        original["scope"]["record"] = "recOther"
        receipt.write_text(json.dumps(original))
        with self.assertRaisesRegex(WelcomeError, "attachment_needs_review"):
            self.run_card("anan")
        self.assertEqual((self.provider.uploads, self.provider.appends), (1, 0))

    def test_uncertain_append_and_bad_remote_bytes_retain_file_for_recovery(self):
        reconcile = self.provider.reconcile
        self.provider.reconcile = Mock(return_value=None)
        with self.assertRaisesRegex(WelcomeError, "upload_unconfirmed"):
            self.run_card()
        local, = self.spool.glob("*.png")
        original = local.read_bytes()
        with self.assertRaisesRegex(WelcomeError, "attachment_needs_review"):
            self.run_card("anan")
        def bad_copy(ref, digest, output, token_hash):
            output.write_bytes(original + b"different")
            return "untrusted"
        self.provider.reconcile = bad_copy
        with self.assertRaisesRegex(WelcomeError, "upload_unconfirmed"):
            self.run_card()
        self.assertEqual(local.read_bytes(), original)
        self.provider.reconcile = reconcile
        self.assertEqual(self.run_card("anan")["card_status"], "stored")
        self.assertFalse(local.exists())
        self.assertEqual(self.provider.appends, 1)
        self.assertEqual(self.render.call_count, 1)

    def test_verified_historical_card_can_be_adopted_and_sent_without_render_or_append(self):
        output = self.spool / "fixture"
        self.provider.render("fixture", {}, output)
        raw = output.read_bytes()
        output.unlink()
        digest = hashlib.sha256(raw).hexdigest()
        self.provider.images["recFixture", digest] = raw
        def historical(record, revision, template, destination, known_attachments=()):
            destination.write_bytes(raw)
            return digest, "simulated-attachment"
        self.provider.historical = historical
        self.assertEqual(self.run_card(send=True)["delivery_status"], "sent")
        self.assertEqual(self.run_card("anan")["artifact_ref"], self.ledger.artifact)
        self.assertFalse(self.render.called)
        self.assertEqual(self.provider.appends, 0)

    def test_revoked_after_upload_claim_releases_only_unsubmitted_attempt(self):
        valid = True
        def authorization(*_):
            if not valid:
                raise PermissionError("revoked")
            return "silaoshi", {"scope": "assigned_work", "owner": "silaoshi"}
        step = self.ledger.step
        def revoke(operation, **args):
            nonlocal valid
            result = step(operation, **args)
            if operation == "begin_upload":
                valid = False
            return result
        self.ledger.step = revoke
        with self.assertRaises(PermissionError):
            self.service.process("recFixture", authorize=authorization)
        self.assertEqual(self.provider.appends, 0)
        self.assertEqual(self.ledger.status, "prepared")
        self.assertEqual(len(list(self.spool.glob("*.png"))), 1)
        self.ledger.step = step
        valid = True
        self.assertEqual(self.service.process("recFixture", authorize=authorization)["card_status"], "stored")
        self.assertFalse(list(self.spool.glob("*.png")))

    def test_restart_cleans_orphan_scratch_but_preserves_pending_card_and_active_worker(self):
        import fcntl
        stale = self.spool / ("scratch-" + "a" * 64)
        active = self.spool / ("scratch-" + "b" * 64)
        pending = self.spool / (self.ledger.work + ".png")
        for directory in [stale, active]:
            directory.mkdir()
            (directory / "verified.png").write_bytes(b"transient download")
        pending.write_bytes(b"uncertain persistent card")
        with self.service.record_lock("b" * 64) as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            WelcomeCardService(self.ledger, self.provider, self.render, self.provider, self.spool, "fixture-v1")
        self.assertFalse(stale.exists())
        self.assertTrue(active.exists())
        self.assertEqual(pending.read_bytes(), b"uncertain persistent card")

    def test_attachment_removed_between_archiving_and_send_is_not_dispatched(self):
        original = self.provider.reconcile
        def reconcile(record, digest, output, token_hash):
            if self.ledger.status == "registered":
                self.provider.images.clear()
            return original(record, digest, output, token_hash)
        self.provider.reconcile = reconcile
        with self.assertRaisesRegex(WelcomeError, "attachment_needs_review"):
            self.run_card(send=True)
        self.assertEqual(self.provider.sends, [])
        self.assertEqual(self.provider.appends, 1)

    def test_removed_registered_attachment_requires_review_without_regeneration(self):
        self.run_card()
        self.provider.images.clear()
        with self.assertRaisesRegex(WelcomeError, "attachment_needs_review"):
            self.run_card("anan", send=True)
        self.assertEqual(self.render.call_count, 1)
        self.assertEqual(self.provider.appends, 1)
        self.assertEqual(self.provider.sends, [])

    def test_source_change_during_render_prevents_append_or_send(self):
        read = self.provider.read
        self.provider.read = Mock(side_effect=[read("r"), {**read("r"), "consent": False}])
        with self.assertRaisesRegex(WelcomeError, "consent_required"):
            self.run_card(send=True)
        self.assertEqual(self.provider.appends, 0)
        self.assertEqual(self.provider.sends, [])

    def test_unknown_image_send_never_replays_and_second_part_keeps_its_own_receipt(self):
        def sender(target, part, content, attempt):
            self.provider.sends.append(part)
            if part == "image":
                raise TimeoutError()
            return "simulated-receipt"
        publisher = Mock(side_effect=sender)
        publisher.target_binding = self.provider.target_binding
        self.service.sender = publisher
        self.assertEqual(self.run_card(send=True)["delivery_status"], "unknown")
        self.assertEqual(self.run_card("anan", send=True)["delivery_status"], "unknown")
        self.assertEqual(self.provider.sends, ["image", "text"])

    def test_target_review_for_second_part_preserves_first_receipt(self):
        step = self.ledger.step
        def blocked_text(operation, **args):
            if operation == "begin_send" and args["part"] == "text":
                raise WelcomeError("approval_required")
            return step(operation, **args)
        self.ledger.step = blocked_text
        self.assertEqual(self.run_card(send=True)["delivery_status"], "partially_sent_awaiting_approval")
        self.assertEqual(self.provider.sends, ["image"])
        self.ledger.step = step
        self.assertEqual(self.run_card("anan", send=True)["delivery_status"], "sent")
        self.assertEqual(self.provider.sends, ["image", "text"])


if __name__ == "__main__":
    unittest.main()
