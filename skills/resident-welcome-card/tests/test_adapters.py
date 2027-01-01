import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

PKG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PKG))
from adapters import CARD_FIELDS, FeishuWelcomeStore, RegisteredWeComSender
from service import PhotoTooLarge, WelcomeError
from support import PNG


HASH = hashlib.sha256(PNG).hexdigest()
INTAKE = {"fields": {"name": "姓名", "nickname": "花名", "phone": "模拟电话", "consent": "模拟同意"},
          "consent_value": "同意"}


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.store = FeishuWelcomeStore({
            "lark_cli": sys.executable, "lark_profile": "isolated-test",
            "base_token": "BaseLocal", "table_id": "tblLocal", "card_field_id": "fldCard",
            "photo_field_name": "照片", "photo_field_id": "fldPhoto", "intake_projection": INTAKE,
        })
        self.raw = {"code": 0, "data": {"record": {
            "record_id": "recTest", "fields": {"姓名": "模拟住客", "模拟电话": "仅摘要",
                                                  "模拟同意": "同意", "照片": [{"file_token": "photoToken", "size": 10}]}}}}
        self.files = [{"file_token": "tokenOther", "size": len(PNG)}, {"file_token": "tokenCard", "size": len(PNG)}]
        self.downloads = {"tokenCard": PNG, "tokenOther": b"x" * len(PNG)}
        self.calls = []
        self.card_column = {"field_id": "fldCard", "name": "欢迎卡片", "type": "attachment"}

    def test_explicit_hermes_context_and_bot_identity(self):
        self.store.hermes_home = str(self.directory)
        with patch("adapters.subprocess.run", return_value=subprocess.CompletedProcess([], 0, b'{"ok":true}')) as run:
            self.store._lark(["api", "GET", "/example"])
        self.assertEqual(run.call_args.kwargs["env"]["HERMES_HOME"], str(self.directory))
        self.assertEqual(run.call_args.args[0][-4:], ["--as", "bot", "--format", "json"])

    def invoke(self, args, cwd=None):
        self.calls.append(list(args))
        if args[:3] == ["api", "POST", "/open-apis/drive/v1/medias/upload_all"]:
            self.assertEqual((Path(cwd) / args[args.index("--file") + 1]).read_bytes(), PNG)
            self.assertEqual(json.loads(args[args.index("--data") + 1]),
                             {"file_name": "local.png", "parent_type": "bitable_file", "parent_node": "BaseLocal", "size": str(len(PNG))})
            return {"code": 0, "data": {"file_token": "tokenCard"}}
        if args[:3] == ["api", "POST", "/open-apis/base/v3/bases/BaseLocal/tables/tblLocal/append_attachments"]:
            self.assertEqual(json.loads(args[args.index("--data") + 1]), {"attachments": {"recTest": {
                "fldCard": [{"file_token": "tokenCard", "image_width": 1, "image_height": 1}]}}})
            return {"code": 0}
        if args[0] == "api":
            self.assertEqual(args[:3], ["api", "GET", "/open-apis/bitable/v1/apps/BaseLocal/tables/tblLocal/records/recTest"])
            return self.raw
        self.assertEqual(args[args.index("--record-id") + 1], "recTest")
        self.assertEqual(args[args.index("--table-id") + 1], "tblLocal")
        self.assertEqual(args[args.index("--base-token") + 1], "BaseLocal")
        if args[1] == "+record-get":
            field = args[args.index("--field-id") + 1]
            self.assertIn(field, ("fldCard", "fldPhoto"))
            values = self.files if field == "fldCard" else self.raw["data"]["record"]["fields"].get("照片", [])
            column = self.card_column if field == "fldCard" else {"field_id": field, "name": "照片", "type": "attachment"}
            return {"data": {"data": [[list(values)]], "record_id_list": ["recTest"], "fields": [column["name"]],
                             "field_id_list": [column["field_id"]], "field_type_list": [column["type"]]}}
        if args[1] == "+record-download-attachment":
            token = args[args.index("--file-token") + 1]
            (Path(cwd) / "download.bin").write_bytes(self.downloads[token])
            return {"ok": True}
        self.fail("unexpected provider call")

    def test_source_uses_one_observation_for_consent_material_and_intake_hash(self):
        with patch.object(self.store, "_lark", self.invoke):
            first = self.store.read("recTest")
            self.assertEqual(set(first["material"]), set(CARD_FIELDS))
            self.assertEqual(first["material"]["姓名"], "模拟住客")
            self.assertIsNone(self.store.arrival_material("recTest")["card_material"])
            self.raw["data"]["record"]["fields"]["欢迎卡片"] = self.files
            self.assertEqual(self.store.arrival_material("recTest", card_name="欢迎卡片")["card_material"], first["revision"])
            self.assertNotIn("仅摘要", repr(first))
            self.assertEqual(first["photo_token"], "photoToken")
            self.raw["data"]["record"]["fields"]["照片"].append({"file_token": "secondPhoto", "size": 12})
            self.assertEqual(first, self.store.read("recTest"))
            expected = self.store.intake.projection(self.raw, "recTest", INTAKE)["field_hash"]
            self.assertEqual(first["intake_field_hash"], expected)
            self.raw["data"]["record"]["fields"]["欢迎卡片"] = self.files
            self.assertEqual(self.store.read("recTest"), first)
            self.raw["data"]["record"]["fields"]["模拟同意"] = "撤回"
            changed = self.store.read("recTest")
            self.assertFalse(changed["consent"])
            self.assertEqual(changed["material"], {})
            self.assertIsNone(changed["photo_token"])
            self.assertNotEqual(first["revision"], changed["revision"])

    def test_photo_is_required_only_to_verify_an_existing_card(self):
        fields = self.raw["data"]["record"]["fields"]
        fields["照片"] = {"unreadable": True}
        with patch.object(self.store, "_lark", self.invoke):
            def observe():
                return self.store.arrival_material("recTest", card_name="欢迎卡片")
            self.assertEqual(observe()["attachment_hashes"], [])
            self.assertIsNone(observe()["card_material"])
            for attachments in (self.files, {"unreadable": True}):
                fields["欢迎卡片"] = attachments
                with self.assertRaises(WelcomeError):
                    observe()

    def test_public_real_name_requires_verified_absence_and_distinct_permission(self):
        fields = self.raw["data"]["record"]["fields"]
        self.store.intake_config["fields"] = {**INTAKE["fields"], "name_public": "楼栋实名展示"}
        with patch.object(self.store, "_lark", self.invoke):
            def observe():
                return self.store.arrival_material("recTest")
            for value in (True, False, "true", 1, None):
                fields["楼栋实名展示"] = value
                self.assertEqual("获准公开姓名" in observe()["material"], value is True)
            fields["楼栋实名展示"] = True
            allowed = observe()
            self.assertEqual(allowed["material"]["获准公开姓名"], "模拟住客")
            for alias in ("小舟", "微信123456789", 0):
                fields["花名"] = alias
                self.assertNotIn("模拟住客", repr(observe()))
            fields["花名"] = {"unknown": True}
            with self.assertRaises(WelcomeError):
                observe()
            del fields["花名"]
            fields["楼栋实名展示"] = False
            self.assertNotEqual(observe()["field_hash"], allowed["field_hash"])
            fields.update({"模拟同意": "撤回", "楼栋实名展示": True})
            self.assertEqual(observe()["material"], {})

    def test_arrival_material_is_public_only_and_never_downloads_photos(self):
        fields = self.raw["data"]["record"]["fields"]
        fields.update({"自我介绍": "喜欢阅读", "内部备注": "private-note", "手机号码": "private-phone",
                       "欢迎卡片": self.files,
                       "兴趣爱好是": {"unavailable": True}})
        with patch.object(self.store, "_lark", self.invoke), patch.object(self.store, "_field_files", side_effect=AssertionError("no photo read")):
            value = self.store.arrival_material("recTest", card_name="欢迎卡片")
            self.assertTrue(value["consent"])
            self.assertEqual(value["material"]["自我介绍"], "喜欢阅读")
            self.assertEqual(value["material"]["兴趣爱好是"], "")
            self.assertNotIn("private-note", repr(value))
            self.assertNotIn("private-phone", repr(value))
            self.assertNotIn("模拟住客", repr(value))
            self.assertNotIn("姓名", value["material"])
            formal = self.store.arrival_material("recTest", formal=True, card_name="欢迎卡片")
            self.assertEqual(formal["material"], value["material"])
            self.assertEqual(formal["verification_fields"]["name"], "模拟住客")
            self.assertEqual(formal["card_material"], value["card_material"])
            hashes = sorted(hashlib.sha256(f["file_token"].encode()).hexdigest() for f in self.files)
            for data in (value, formal):
                self.assertEqual(data["attachment_hashes"], hashes)
                self.assertNotIn("tokenCard", repr(data))
            del fields["欢迎卡片"]
            self.assertEqual(self.store.arrival_material("recTest", card_name="欢迎卡片")["attachment_hashes"], [])
            fields["模拟同意"] = "撤回"
            self.assertEqual(self.store.arrival_material("recTest")["material"], {})

    def test_renamed_card_column_is_bound_by_id_not_old_name_or_photo(self):
        fields = self.raw["data"]["record"]["fields"]
        fields["原卡存档"] = self.files
        fields["欢迎卡片"] = [{"file_token": "wrong", "size": 100}]
        self.card_column["name"] = "原卡存档"
        with patch.object(self.store, "_lark", self.invoke):
            for formal in (False, True):
                name, hashes = self.store.arrival_attachments("recTest")
                receipt = self.store.arrival_material("recTest", formal=formal, card_name=name)
                self.assertEqual(receipt["attachment_hashes"], sorted(hashes))
            fields["原卡存档"] = []
            self.assertFalse(self.store.arrival_material("recTest", card_name=name)["attachment_hashes"])
            for change in ({"type": "text"}, {"field_id": "fldWrong"}, {"name": "照片"}, {"name": ""}):
                with patch.dict(self.card_column, change), self.assertRaises(WelcomeError):
                    self.store.arrival_attachments("recTest")

    def test_cli_wrapper_uses_the_same_authoritative_row(self):
        with patch.object(self.store, "_lark", self.invoke):
            expected = self.store.read("recTest")
        for data in (self.raw, self.raw["data"]):
            with self.subTest(keys=list(data)):
                def wrapped(args, cwd=None):
                    return {"ok": True, "data": data} if args[0] == "api" else self.invoke(args, cwd)
                with patch.object(self.store, "_lark", wrapped):
                    self.assertEqual(self.store.read("recTest"), expected)

    def test_internal_notice_and_standalone_welcome_keep_original_wording(self):
        fields = self.raw["data"]["record"]["fields"]
        fields.update({"花名": "模拟小林", "手机号码": "模拟号码", "预计入住时间": "2026-11-30",
                       "入住房型": "模拟房型", "计划入住天数": 3})
        with patch.object(self.store, "_lark", self.invoke):
            notice = self.store.application_notice("recTest")
            self.assertEqual(notice["welcome"], "让我们一起欢迎秦托邦新居民：模拟小林✨")
            self.assertIn("📱 手机：模拟号码\n📅 预计入住：2026/11/30", notice["notice"])
            self.assertIn("table=tblLocal&record=recTest", notice["notice"])
            fields["模拟同意"] = "不同意"
            self.assertTrue(self.store.application_notice("recTest")["notice"].endswith("申请人未同意展示成员卡片"))

    def test_subject_requires_original_record_link_or_exact_unique_name(self):
        url = "https://qintopia.feishu.cn/base/BaseLocal?table=tblLocal&record=recTest"
        self.assertTrue(self.store.matches_subject(url, "recTest"))
        self.assertFalse(self.store.matches_subject(url.replace("BaseLocal", "Other"), "recTest"))
        row = {"record_id": "recTest", "fields": {"花名": "模拟小林"}}
        reply = {"data": {"has_more": False, "items": [row]}}
        with patch.object(self.store, "_lark", return_value=reply):
            self.assertTrue(self.store.matches_subject("模拟小林", "recTest"))
            reply["data"]["items"].append({**row, "record_id": "recOther"})
            self.assertFalse(self.store.matches_subject("模拟小林", "recTest"))

    def test_unreadable_photo_cannot_be_treated_as_an_empty_field(self):
        del self.raw["data"]["record"]["fields"]["照片"]
        with patch.object(self.store, "_lark", self.invoke):
            with patch.object(self.store, "_field_files", side_effect=WelcomeError("operation_unavailable")):
                with self.assertRaisesRegex(WelcomeError, "operation_unavailable"):
                    self.store.read("recTest")
            with patch.object(self.store, "_field_files", return_value=[("unprojectedPhoto", 12)]):
                with self.assertRaisesRegex(WelcomeError, "source_changed"):
                    self.store.read("recTest")
            self.assertIsNone(self.store.read("recTest")["photo_token"])

    def test_history_needs_matching_provenance_and_current_field_bytes(self):
        index = self.directory.resolve() / "historical-index.json"
        scope = hashlib.sha256(b"BaseLocal/tblLocal/fldCard").hexdigest()
        revision = "3" * 64
        row = {"status": "verified", "revision": revision, "template_version": "V10",
               "sha256": HASH, "file_token": "tokenCard"}
        def write(rows):
            index.write_text(json.dumps({"version": 1, "resource_sha256": scope, "records": {"recTest": rows}}))
            index.chmod(0o600)
        self.store.historical_index = str(index)
        self.files = [item for item in self.files if item["file_token"] == "tokenCard"]
        destination = self.directory / "verified.png"
        with patch.object(self.store, "_lark", self.invoke):
            write([row])
            historical = self.store.historical("recTest", revision, "V10", destination)
            self.assertEqual(historical, (HASH, "tokenCard"))
            self.assertEqual(destination.read_bytes(), PNG)
            self.assertIsNone(self.store.historical("recTest", revision, "new-template", destination))
            self.downloads["tokenCard"] = b"x" * len(PNG)
            with self.assertRaisesRegex(WelcomeError, "attachment_needs_review"):
                self.store.historical("recTest", revision, "V10", destination)
            self.files = [f for f in self.files if f["file_token"] != "tokenCard"]
            with self.assertRaisesRegex(WelcomeError, "attachment_needs_review"):
                self.store.historical("recTest", revision, "V10", destination)
            write([dict(row, status="needs_review")])
            with self.assertRaisesRegex(WelcomeError, "attachment_needs_review"):
                self.store.historical("recTest", revision, "V10", destination)
            write([row, row])
            with self.assertRaisesRegex(WelcomeError, "attachment_needs_review"):
                self.store.historical("recTest", revision, "V10", destination)
            write([])
            self.assertIsNone(self.store.historical("recTest", revision, "V10", destination))
            index.write_text(index.read_text().replace(scope, "0" * 64))
            with self.assertRaisesRegex(WelcomeError, "incomplete_configuration"):
                self.store.historical("recTest", revision, "V10", destination)

    def test_known_prior_revision_does_not_authorize_an_unidentified_attachment(self):
        destination = self.directory / "verified.png"
        revision = "1" * 64
        known = {hashlib.sha256(x["file_token"].encode()).hexdigest() for x in self.files}
        index = self.directory.resolve() / "history.json"
        missing = {"version": 1, "resource_sha256": self.store.resource_sha256, "records": {}}
        index.write_text(json.dumps(missing))
        index.chmod(0o600)
        with patch.object(self.store, "_lark", self.invoke):
            for configured in (None, str(index)):
                with self.subTest(index=bool(configured)):
                    self.store.historical_index = configured
                    with self.assertRaisesRegex(WelcomeError, "attachment_needs_review"):
                        self.store.historical("recTest", revision, "V10", destination)
                    self.assertIsNone(self.store.historical("recTest", revision, "V10", destination, known))
            verified = {"status": "verified", "template_version": "V10", "revision": revision,
                        "sha256": HASH, "file_token": "tokenCard"}
            missing["records"]["recTest"] = [verified]
            index.write_text(json.dumps(missing))
            with self.assertRaisesRegex(WelcomeError, "attachment_needs_review"):
                self.store.historical("recTest", revision, "V10", destination)
            self.assertEqual(self.store.historical("recTest", revision, "V10", destination, known), (HASH, "tokenCard"))
            missing["records"]["recTest"].append(dict(verified, status="needs_review", file_token="tokenOther"))
            index.write_text(json.dumps(missing))
            with self.assertRaisesRegex(WelcomeError, "attachment_needs_review"):
                self.store.historical("recTest", revision, "V10", destination, known)

    def test_uses_native_append_and_downloads_the_attached_bytes(self):
        local, verified = self.directory / "local.png", self.directory / "verified.png"
        local.write_bytes(PNG)
        with patch.object(self.store, "_lark", self.invoke):
            uploaded = self.store.upload_media(local, HASH)
            self.store.attach_media("recTest", uploaded, local)
            token = self.store.reconcile("recTest", HASH, verified)
        self.assertEqual(token, "tokenCard")
        self.assertEqual(verified.read_bytes(), PNG)
        self.assertEqual([a[1] for a in self.calls],
                         ["POST", "POST", "+record-get", "+record-download-attachment",
                          "+record-download-attachment", "+record-get"])

    def test_only_structured_scope_refusal_allows_link_retry(self):
        for stderr, expected in ((b'{"error":{"code":99991672}}', "attachment_permission_required"),
                                 (b'warning 99991672', "operation_unavailable")):
            reply = subprocess.CompletedProcess([], 1, b"", stderr)
            with patch("adapters.subprocess.run", return_value=reply), self.assertRaisesRegex(WelcomeError, expected):
                self.store._lark(["api", "POST", self.store._append_endpoint()])

    def test_reconcile_selected_token_among_identical_attachments(self):
        destination = self.directory / "verified.png"
        self.downloads["tokenOther"] = PNG
        token_hash = hashlib.sha256(b"tokenCard").hexdigest()
        with patch.object(self.store, "_lark", self.invoke):
            received = self.store.reconcile("recTest", HASH, destination, token_hash)
            self.assertEqual(received, "tokenCard")
            self.assertEqual(destination.read_bytes(), PNG)
            downloads = [a[a.index("--file-token") + 1] for a in self.calls if "--file-token" in a]
            self.assertEqual(downloads, ["tokenCard"])
            self.assertIsNone(self.store.reconcile("recTest", HASH, destination, "0" * 64))

    def test_unmatched_bytes_and_removed_membership_are_not_receipts(self):
        destination = self.directory / "verified.png"
        with patch.object(self.store, "_lark", self.invoke):
            self.assertIsNone(self.store.reconcile("recTest", "0" * 64, destination))
        self.assertFalse(destination.exists())
        def changed(args, cwd=None):
            result = self.invoke(args, cwd)
            if args[1] == "+record-download-attachment" and args[args.index("--file-token") + 1] == "tokenCard":
                self.files.clear()
            return result
        with patch.object(self.store, "_lark", changed), self.assertRaises(WelcomeError):
            self.store.reconcile("recTest", HASH, destination)
        self.assertFalse(destination.exists())

    def test_original_photo_formats_keep_source_bytes_and_extension(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("original photo decoding requires the production Pillow dependency")
        source = {"consent": True, "photo_token": "photoToken"}
        attachment = self.raw["data"]["record"]["fields"]["照片"][0]
        for fmt in ("JPEG", "WEBP", "GIF", "PNG"):
            with self.subTest(format=fmt), patch.object(self.store, "_lark", self.invoke):
                image = Image.new("RGB", (12, 8), "navy")
                output = io.BytesIO()
                frames = dict(save_all=True, append_images=[Image.new("RGB", image.size, "red")],
                              duration=100, loop=0) if fmt in ("GIF", "WEBP") else {}
                image.save(output, format=fmt, **frames)
                original = output.getvalue()
                attachment["size"] = len(original)
                self.downloads["photoToken"] = original
                ready = self.store.source_photo("recTest", source, self.directory)
                self.assertEqual(ready.suffix, "." + fmt.lower())
                self.assertEqual(ready.read_bytes(), original)

    def test_oversize_original_photo_stops_on_reported_or_actual_bytes(self):
        limit = 10 * 1024 * 1024
        source = {"consent": True, "photo_token": "photoToken"}
        attachment = self.raw["data"]["record"]["fields"]["照片"][0]
        attachment["size"] = limit + 1
        with patch.object(self.store, "_lark", self.invoke), patch.object(self.store, "_download") as download:
            with self.assertRaises(PhotoTooLarge):
                self.store.source_photo("recTest", source, self.directory)
            download.assert_not_called()
            attachment["size"] = limit
            local = self.directory / "download.bin"
            with local.open("wb") as stream:
                stream.truncate(limit + 1)
            download.return_value = local
            with self.assertRaises(PhotoTooLarge):
                self.store.source_photo("recTest", source, self.directory)
            download.assert_called_once()

    def test_channel_allows_exact_photo_limit_and_never_launches_for_one_byte_over(self):
        program = self.directory / "sender.py"
        program.write_text("# isolated test fixture\n")
        spec = {"script": str(program), "sha256": hashlib.sha256(program.read_bytes()).hexdigest()}
        sender = RegisteredWeComSender({"python": sys.executable, "targets": {"photos": {
            "namespace": "simulation", "conversation_ref": "test-group", "allowed_profiles": ["anan"],
            "manual_delivery": "requested_media", "text": spec, "image": spec}}})
        image = self.directory.resolve() / "photo.png"
        with image.open("wb") as stream:
            stream.write(PNG)
            stream.truncate(10 * 1024 * 1024)
        response = b'{"ok":true,"chat_id":"test-group","message_id":"sim-photo"}'
        with patch.object(sender, "_execute", return_value=subprocess.CompletedProcess([], 0, response)) as run:
            self.assertEqual(sender("photos", "photo", image, "attempt"), "sim-photo")
            with image.open("ab") as stream:
                stream.write(b"x")
            with self.assertRaises(PhotoTooLarge):
                sender("photos", "photo", image, "attempt")
            run.assert_called_once()

    def test_private_text_and_image_receipts_are_target_bound(self):
        program = self.directory / "sender.py"
        program.write_text("# isolated test fixture\n")
        spec = {"script": str(program), "sha256": hashlib.sha256(program.read_bytes()).hexdigest()}
        sender = RegisteredWeComSender({"python": sys.executable,
                                       "targets": {"staff": {"namespace": "simulation", "text": spec, "image": spec,
                                                             "allowed_profiles": ["test-authorized"],
                                                             "conversation_ref": "test-group"}}})
        self.assertEqual(sender.target_binding("staff", "test-authorized"), ("simulation", "test-group"))
        self.assertIsNone(sender.target_binding("staff", "other-agent"))
        self.assertIsNone(sender.target_binding("other", "test-authorized"))
        response = {"ok": True, "chat_id": "test-group", "message_id": "id01"}
        def success(argv, **kw):
            self.assertEqual(argv.count("test-group"), 1)
            self.assertNotIn("模拟文本", argv)
            if "--file" in argv:
                private = Path(argv[argv.index("--file") + 1])
                self.assertEqual(private.read_text(), "模拟文本")
                self.assertEqual(private.stat().st_mode & 0o077, 0)
                self.assertIn("--bypass-filter", argv)
                channel = f"[wecom_delivery] sent chat_id={response['chat_id']} message_id={response.get('message_id')}"
                stdout = ("local diagnostic\n" + channel + "\n").encode()
            else:
                self.assertEqual(argv[argv.index("--caption") + 1], "")
                stdout = json.dumps(response).encode()
            return subprocess.CompletedProcess(argv, 0, stdout, b"")
        with patch("adapters.subprocess.run", side_effect=success) as run:
            self.assertEqual(sender("staff", "text", "模拟文本", "attempt1"), "id01")
            self.assertFalse(Path(run.call_args.args[0][-1]).exists())
            image = self.directory / "verified.png"
            image.write_bytes(PNG)
            self.assertEqual(sender("staff", "image", image, "attempt2"), "id01")
            response["chat_id"] = "different-group"
            with self.assertRaises(WelcomeError):
                sender("staff", "image", image, "attempt3")
            response["chat_id"] = "test-group"
            response.pop("message_id")
            with self.assertRaises(WelcomeError):
                sender("staff", "text", "模拟文本", "attempt4")
            before = run.call_count
            program.write_text("# replaced fixture\n")
            with self.assertRaises(WelcomeError):
                sender("staff", "text", "模拟文本", "attempt5")
            self.assertEqual(before, run.call_count)


if __name__ == "__main__":
    unittest.main()
