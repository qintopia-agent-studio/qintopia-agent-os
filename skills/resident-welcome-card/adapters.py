"""Host-only I/O for a single configured Feishu application table and reviewed senders."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import tempfile
import warnings
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

from profile_access import GATEWAY_RULES, gateway_part_allowed, identifier, peer_uid, private_file, unique_json
from service import MAX_CARD_BYTES, PhotoTooLarge, WelcomeError, png_hash


CARD_FIELDS = ("姓名", "花名", "你的家乡", "专业|职业", "兴趣爱好是", "您最期待在社区入住期间获得什么")
MAX_PHOTO_BYTES = 64 * 1024 * 1024
MAX_WECOM_PHOTO_BYTES = 10 * 1024 * 1024
INTAKE_PATH = Path(__file__).resolve().parents[1] / "pms-operations" / "application_intake.py"


def require(condition, code="incomplete_configuration"):
    if not condition:
        raise WelcomeError(code)


def check_wecom_photo_size(size):
    if size > MAX_WECOM_PHOTO_BYTES:
        raise PhotoTooLarge()


def load_intake():
    spec = importlib.util.spec_from_file_location("_welcome_application_intake", INTAKE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def valid_id(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def checked_record(record):
    require(valid_id(record, r"rec[A-Za-z0-9]{1,100}"), "invalid_request")
    return record


def checked_binary(path):
    path = Path(path)
    require(path.is_absolute() and path.is_file() and os.access(path, os.X_OK))
    return str(path.resolve(strict=True))


def material_text(value):
    if value is None:
        return ""
    if type(value) is str:
        text = value
    elif type(value) is list:
        if all(type(item) is str for item in value):
            text = "、".join(value)
        else:
            require(all(isinstance(item, dict) and set(item) <= {"text", "type"}
                        and isinstance(item.get("text"), str) for item in value), "source_changed")
            text = "".join(item["text"] for item in value)
    else:
        raise WelcomeError("source_changed")
    require(len(text) <= 2048 and "\x00" not in text, "source_changed")
    return text.strip()


def attachment_cells(raw):
    if raw is None:
        return []
    require(isinstance(raw, list), "attachment_needs_review")
    result = []
    for obj in raw:
        require(isinstance(obj, dict) and valid_id(obj.get("file_token"), r"[A-Za-z0-9_-]{1,200}")
                and type(obj.get("size")) is int and obj["size"] > 0, "attachment_needs_review")
        result.append((obj["file_token"], obj["size"]))
    return result


class FeishuWelcomeStore:
    def __init__(self, config):
        self.cli = checked_binary(config["lark_cli"])
        self.profile = config["lark_profile"]
        self.hermes_home = config.get("hermes_home")
        if self.hermes_home is not None:
            require(isinstance(self.hermes_home, str) and Path(self.hermes_home).is_absolute()
                    and Path(self.hermes_home).is_dir())
        self.base = config["base_token"]
        self.table = config["table_id"]
        self.card_field = config["card_field_id"]
        self.photo_field = config["photo_field_name"]
        self.photo_field_id = config["photo_field_id"]
        self.historical_index = config.get("historical_index")
        self.resource_sha256 = hashlib.sha256(f"{self.base}/{self.table}/{self.card_field}".encode()).hexdigest()
        self.intake = load_intake()
        self.intake_config = dict(config["intake_projection"])
        self.intake.validate_fields(self.intake_config)
        require(valid_id(self.profile, r"[A-Za-z0-9_-]{1,80}")
                and valid_id(self.base, r"[A-Za-z0-9]{1,160}")
                and valid_id(self.table, r"tbl[A-Za-z0-9]{1,100}")
                and valid_id(self.card_field, r"fld[A-Za-z0-9]{1,100}")
                and valid_id(self.photo_field_id, r"fld[A-Za-z0-9]{1,100}")
                and self.photo_field_id != self.card_field and self.photo_field == "照片")

    def _lark(self, args, cwd=None):
        try:
            reply = subprocess.run(
                [self.cli, "--profile", self.profile, *args, "--as", "bot", "--format", "json"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                cwd=cwd or "/", timeout=120, check=False,
                env={**os.environ, "HERMES_HOME": self.hermes_home} if self.hermes_home else None,
            )
            if reply.returncode and args[:3] == ["api", "POST", self._append_endpoint()]:
                # Only Feishu's explicit denial proves the append never took effect.
                for channel in (reply.stdout, reply.stderr):
                    if not channel or len(channel) > 512 * 1024:
                        continue
                    try:
                        data = json.loads(channel)
                    except (ValueError, UnicodeError):
                        continue
                    if isinstance(data, dict):
                        error = data.get("error", {})
                        if data.get("code") == 99991672 or (isinstance(error, dict) and error.get("code") == 99991672):
                            raise WelcomeError("attachment_permission_required")
            require(reply.returncode == 0 and len(reply.stdout) <= 512 * 1024, "operation_unavailable")
            raw = json.loads(reply.stdout)
            require(isinstance(raw, dict) and raw.get("ok") is not False
                    and raw.get("code", 0) == 0, "operation_unavailable")
            return raw
        except WelcomeError:
            raise
        except (OSError, subprocess.TimeoutExpired, ValueError):
            raise WelcomeError("operation_unavailable") from None

    def _record_args(self, operation, record):
        return ["base", operation, "--base-token", self.base, "--table-id", self.table,
                "--record-id", checked_record(record)]

    def _read_row(self, record, *, include_fields=False):
        # The intake service hashes the official GET record representation, not the
        # normalized cells returned by +record-get. Use that exact form and projection.
        path = f"/open-apis/bitable/v1/apps/{self.base}/tables/{self.table}/records/{checked_record(record)}"
        reply = self._lark(["api", "GET", path])
        raw = reply
        if "code" not in reply and reply.get("ok") is True and isinstance(reply.get("data"), dict):
            payload = reply["data"]
            raw = payload if "code" in payload else {"code": 0, "data": payload}
        try:
            observed = self.intake.projection(raw, record, self.intake_config, include_fields=include_fields)
        except (ValueError, TypeError, AttributeError, KeyError):
            raise WelcomeError("source_changed") from None
        return raw["data"]["record"]["fields"], observed

    def read(self, record):
        fields, observed = self._read_row(record)
        consent = observed["valid"] and observed["consent_active"]
        material = {key: material_text(fields.get(key)) for key in CARD_FIELDS} if consent else {}
        photos = attachment_cells(fields.get(self.photo_field)) if consent else []
        if consent:
            projected = self._field_files(record, self.photo_field_id)
            require(photos[:1] == projected[:1], "source_changed")
        # Preserve the existing first-photo selection in the application's own order.
        photo = photos[0][0] if photos else None
        revision = self.intake.fingerprint({"consent": consent, "material": material, "photo_token": photo})
        return {"consent": consent, "revision": revision, "material": material, "photo_token": photo,
                "intake_field_hash": observed["field_hash"], "resource_sha256": self.resource_sha256}

    def created_after(self, record, cutoff):
        # Batch GET includes system fields. Never infer creation from callback or edit time.
        path = f"/open-apis/bitable/v1/apps/{self.base}/tables/{self.table}/records/batch_get"
        result = self._lark(["api", "POST", path, "--data", json.dumps({
            "record_ids": [checked_record(record)], "automatic_fields": True})])
        data = result["data"]
        if data.get("code") == 0:
            data = data["data"]
        rows = data.get("records")
        require(isinstance(rows, list) and len(rows) == 1 and rows[0].get("record_id") == record
                and type(rows[0].get("created_time")) is int, "case_not_ready")
        return rows[0]["created_time"] > cutoff

    def arrival_material(self, record, *, formal=False, card_name=None):
        fields, observed = self._read_row(record, include_fields=True)
        consent = observed["valid"] and observed["consent_active"]
        material = {}
        if consent:
            for key in (*CARD_FIELDS, "自我介绍"):
                try:
                    material[key] = material_text(fields.get(key))
                except WelcomeError:
                    material[key] = ""
        # The row and stable field-ID observations must agree before sending.
        # With no archived card, the private photo column is irrelevant.
        attachments = (attachment_cells(fields.get(card_name))
                       if consent and card_name is not None else [])
        revision = None
        if attachments:
            photos = attachment_cells(fields.get(self.photo_field))
            revision = self.intake.fingerprint({"consent": True, "material": {key: material[key] for key in CARD_FIELDS},
                                                "photo_token": photos[0][0] if photos else None})
        material.pop("姓名", None)
        if consent:
            projection = observed["fields"]
            alias = projection["nickname"]
            material["花名"] = alias if isinstance(alias, str) else ""
            if (alias in (None, "") and projection.get("name_public") is True
                    and isinstance(projection.get("name"), str)):
                material["获准公开姓名"] = projection["name"]
        result = {"consent": consent, "material": material, "field_hash": observed["field_hash"],
                  "resource_sha256": self.resource_sha256, "card_material": revision}
        if consent and card_name is not None:
            result["attachment_hashes"] = sorted(hashlib.sha256(token.encode()).hexdigest()
                                                 for token, _ in attachments)
        if formal and consent:
            # Only the private ledger verifies this projection against the intake
            # digest. Never add it to material, tool arguments, logs or messages.
            result["verification_fields"] = observed["fields"]
        return result

    def arrival_attachments(self, record):
        # The CLI returns aligned fields, field IDs and field types for
        # this projection. No schema permission or column-name fallback.
        names, files = self._field_observation(record, self.card_field)
        require(isinstance(names, list) and len(names) == 1 and isinstance(names[0], str)
                and names[0].strip() and names[0] != self.photo_field, "attachment_needs_review")
        return names[0], [hashlib.sha256(token.encode()).hexdigest() for token, _ in files]

    def application_notice(self, record):
        fields, observed = self._read_row(record)
        require(observed["valid"], "case_not_ready")
        def scalar(key):
            value = fields.get(key)
            return str(value) if type(value) in (int, float) else material_text(value)
        date = scalar("预计入住时间")
        if re.fullmatch(r"\d+(?:\.0+)?", date):
            number = int(float(date))
            seconds = number / 1000 if number > 10000000000 else number
            try:
                date = datetime.fromtimestamp(seconds, timezone(timedelta(hours=8))).strftime("%Y/%m/%d")
            except (OverflowError, OSError, ValueError):
                raise WelcomeError("source_changed") from None
        else:
            match = re.match(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", date)
            if match:
                year, month, day = map(int, match.groups())
                date = f"{year:04d}/{month:02d}/{day:02d}"
        name = scalar("姓名")
        label = scalar("花名") or name
        link = f"https://qintopia.feishu.cn/base/{self.base}?table={self.table}&record={checked_record(record)}"
        suffix = ("✅ 申请人已同意展示！！老板们，我马上制作卡片，请您稍等 👇" if observed["consent_active"]
                  else "⚠️ 申请人未同意展示成员卡片")
        notice = (f"收到新入驻申请，待处理确认：\n👤 申请人：{name}\n📱 手机：{scalar('手机号码')}\n"
                  f"📅 预计入住：{date}\n🏠 房型：{scalar('入住房型')}\n⏱ 计划天数：{scalar('计划入住天数')}\n"
                  f"🔗 {link}\n{suffix}")
        return {"notice": notice, "welcome": f"让我们一起欢迎秦托邦新居民：{label}✨",
                "consent": observed["consent_active"], "field_hash": observed["field_hash"]}

    def matches_subject(self, subject, record):
        if subject == record:
            return True
        if subject.startswith("https://"):
            url = urlsplit(subject)
            query = parse_qs(url.query)
            return (url.netloc == "qintopia.feishu.cn" and url.path == "/base/" + self.base
                    and query.get("table") == [self.table] and query.get("record") == [record])
        if subject.startswith("rec") or not 0 < len(subject) <= 80:
            return False
        return self.resolve_subject(subject) == record

    def resolve_subject(self, subject):
        require(identifier(subject) and len(subject) <= 80, "invalid_request")
        conditions = [{"field_name": field, "operator": "is", "value": [subject]} for field in ("姓名", "花名")]
        query = {"field_names": ["姓名", "花名"], "filter": {"conjunction": "or", "conditions": conditions}}
        path = f"/open-apis/bitable/v1/apps/{self.base}/tables/{self.table}/records/search"
        reply = self._lark(["api", "POST", path, "--params", '{"page_size":2}', "--data", json.dumps(query)])
        data = reply.get("data", {})
        if data.get("code") == 0:
            data = data["data"]
        items = data.get("items", [])
        if (data.get("has_more") is False and isinstance(items, list) and len(items) == 1
                and subject in
                (material_text(items[0].get("fields", {}).get(key)) for key in ("姓名", "花名"))):
            return checked_record(items[0].get("record_id"))
        return None

    def source_photo(self, record, source, directory):
        photos = self._field_files(record, self.photo_field_id)
        require(source["consent"] and photos and photos[0][0] == source["photo_token"], "attachment_needs_review")
        check_wecom_photo_size(photos[0][1])
        photo = self._download(record, photos[0][0], directory)
        size = photo.stat().st_size
        check_wecom_photo_size(size)
        require(size == photos[0][1], "attachment_needs_review")
        from PIL import Image

        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(photo) as image:
                require(image.format in ("PNG", "JPEG", "WEBP", "GIF"), "attachment_needs_review")
                suffix = image.format.lower()
                image.verify()
        require(self._field_files(record, self.photo_field_id)[:1] == photos[:1], "source_changed")
        ready = directory / ("photo." + suffix)
        os.replace(photo, ready)
        return ready

    def _field_files(self, record, field):
        return self._field_observation(record, field)[1]

    def _field_observation(self, record, field):
        data = self._lark([*self._record_args("+record-get", record), "--field-id", field]).get("data")
        require(isinstance(data, dict) and data.get("record_id_list") == [record] and data.get("field_id_list") == [field]
                and data.get("field_type_list") == ["attachment"], "attachment_needs_review")
        rows = data.get("data")
        require(isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], list)
                and len(rows[0]) == 1, "attachment_needs_review")
        return data.get("fields"), attachment_cells(rows[0][0])

    def _download(self, record, token, directory):
        self._lark([*self._record_args("+record-download-attachment", record),
                    "--file-token", token, "--output", "./download.bin"], cwd=directory)
        out = directory / "download.bin"
        require(not out.is_symlink() and out.is_file(), "attachment_needs_review")
        return out

    def _verify_token(self, record, token, size, digest, destination):
        if size > MAX_CARD_BYTES:
            return False
        with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
            data = self._download(record, token, Path(scratch))
            require(data.stat().st_size == size, "attachment_needs_review")
            if hashlib.sha256(data.read_bytes()).hexdigest() != digest:
                return False
            require((token, size) in self._field_files(record, self.card_field), "attachment_needs_review")
            os.replace(data, destination)
            return True

    def reconcile(self, record, expected_sha256, destination_path, token_hash=None):
        require(valid_id(expected_sha256, r"[a-f0-9]{64}")
                and (token_hash is None or valid_id(token_hash, r"[a-f0-9]{64}")), "artifact_conflict")
        for token, size in self._field_files(record, self.card_field):
            if token_hash is not None and hashlib.sha256(token.encode()).hexdigest() != token_hash:
                continue
            if self._verify_token(record, token, size, expected_sha256, Path(destination_path)):
                return token
        return None

    def historical(self, record, revision, template_version, destination, known_attachments=()):
        """Allow only attachments with provenance for this exact row and field."""
        checked_record(record)
        require(all(valid_id(digest, r"[a-f0-9]{64}") for digest in known_attachments), "attachment_needs_review")
        rows = []
        if self.historical_index:
            try:
                index = unique_json(private_file(self.historical_index, limit=2 * 1024 * 1024))
            except (OSError, TypeError, ValueError):
                raise WelcomeError("incomplete_configuration") from None
            require(isinstance(index, dict) and type(index.get("version")) is int and index["version"] == 1
                    and index.get("resource_sha256") == self.resource_sha256 and isinstance(index.get("records"), dict),
                    "incomplete_configuration")
            rows = index["records"].get(record, [])
        require(isinstance(rows, list), "attachment_needs_review")
        known = set(known_attachments)
        for row in rows:
            # A mixed verified/unresolved history still needs an operator to identify
            # the intended version before automatic reuse or rendering.
            require(isinstance(row, dict) and row.get("status") == "verified"
                    and valid_id(row.get("sha256"), r"[0-9a-f]{64}")
                    and valid_id(row.get("file_token"), r"[A-Za-z0-9_-]{1,200}")
                    and valid_id(row.get("revision"), r"[0-9a-f]{64}")
                    and valid_id(row.get("template_version"), r"[A-Za-z0-9._-]{1,80}"), "attachment_needs_review")
            known.add(hashlib.sha256(row["file_token"].encode()).hexdigest())
        current = self._field_files(record, self.card_field)
        require(all(hashlib.sha256(token.encode()).hexdigest() in known for token, _ in current),
                "attachment_needs_review")
        matches = [row for row in rows if row["revision"] == revision and row["template_version"] == template_version]
        if not matches:
            return None
        require(len(matches) == 1, "attachment_needs_review")
        digest, token = matches[0]["sha256"], matches[0]["file_token"]
        size = dict(current).get(token)
        require(size and self._verify_token(record, token, size, digest, Path(destination)), "attachment_needs_review")
        return digest, token

    def _append_endpoint(self):
        return f"/open-apis/base/v3/bases/{self.base}/tables/{self.table}/append_attachments"

    def upload_media(self, path, expected_sha256):
        path = Path(path)
        require(not path.is_symlink() and png_hash(path) == expected_sha256, "artifact_conflict")
        form = {"file_name": path.name, "parent_type": "bitable_file",
                "parent_node": self.base, "size": str(path.stat().st_size)}
        reply = self._lark(["api", "POST", "/open-apis/drive/v1/medias/upload_all",
                            "--file", "./" + path.name, "--data", json.dumps(form)], cwd=path.parent)
        data = reply.get("data")
        if isinstance(data, dict) and data.get("code") == 0:
            data = data.get("data")
        require(isinstance(data, dict) and valid_id(data.get("file_token"), r"[A-Za-z0-9_-]{1,200}"),
                "upload_unconfirmed")
        return data["file_token"]

    def attach_media(self, record, token, path):
        require(valid_id(token, r"[A-Za-z0-9_-]{1,200}"), "attachment_needs_review")
        with path.open("rb") as image:
            header = image.read(24)
        require(len(header) == 24 and header[:16] == b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR", "artifact_conflict")
        width, height = struct.unpack(">II", header[16:24])
        require(width > 0 and height > 0, "artifact_conflict")
        item = {"file_token": token, "image_width": width, "image_height": height}
        body = {"attachments": {checked_record(record): {self.card_field: [item]}}}
        self._lark(["api", "POST", self._append_endpoint(), "--data", json.dumps(body)])

    def render(self, record, source, output_path):
        from PIL import Image
        from renderer_v10 import generate_card

        require(source["consent"] is True and set(source["material"]) == set(CARD_FIELDS), "source_changed")
        require(source["material"]["姓名"] or source["material"]["花名"], "source_changed")
        output_path = Path(output_path)
        with tempfile.TemporaryDirectory(dir=output_path.parent) as scratch:
            photo = None
            token = source["photo_token"]
            if token:
                photos = self._field_files(record, self.photo_field_id)
                require(photos and photos[0][0] == token, "source_changed")
                require(photos[0][1] <= MAX_PHOTO_BYTES, "attachment_needs_review")
                photo = self._download(record, token, Path(scratch))
                require(photo.stat().st_size == photos[0][1], "source_changed")
                try:
                    with warnings.catch_warnings():
                        warnings.simplefilter("error", Image.DecompressionBombWarning)
                        with Image.open(photo) as img:
                            require(img.format in {"JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF", "AVIF", "HEIF", "MPO"},
                                    "attachment_needs_review")
                            img.verify()
                except (OSError, SyntaxError, Image.DecompressionBombWarning, Image.DecompressionBombError):
                    raise WelcomeError("attachment_needs_review") from None
            generate_card(source["material"], str(photo) if photo else None, str(output_path))


class RegisteredWeComSender:
    """Resolve only immutable, reviewed per-target bindings from private host config."""
    def __init__(self, config):
        self.routes = {}
        self.manual_routes = {}
        self.internal_routes = {}
        if not config:
            return
        self.gateway = config.get("gateway")
        if self.gateway is not None:
            require(Path(self.gateway["socket"]).is_absolute() and type(self.gateway["uid"]) is int)
        else:
            self.python = checked_binary(config["python"])
        for logical_name, route in config["targets"].items():
            require(isinstance(logical_name, str) and 0 < len(logical_name) <= 80)
            namespace = route["namespace"]
            chat_id = route["conversation_ref"]
            profiles = route["allowed_profiles"]
            require(isinstance(namespace, str) and 0 < len(namespace) <= 150
                    and valid_id(chat_id, r"[A-Za-z0-9._@:\-]{1,200}")
                    and isinstance(profiles, list) and profiles
                    and all(valid_id(p, r"[a-z][a-z0-9_-]{0,63}") for p in profiles)
                    and len(set(profiles)) == len(profiles))
            programs = {}
            for part in (() if self.gateway is not None else ("image", "text")):
                spec = route[part]
                script = Path(spec["script"])
                require(script.is_absolute() and script.is_file() and not script.is_symlink()
                        and valid_id(spec["sha256"], r"[0-9a-f]{64}"))
                programs[part] = (script, spec["sha256"])
            self.routes[logical_name] = (namespace, chat_id, frozenset(profiles), programs)
            manual = route.get("manual_delivery")
            require(manual in (None, "operations", "requested_media", "automatic"))
            if route.get("internal_only") is True:
                require(self.gateway and manual and GATEWAY_RULES.get(logical_name) == manual
                        and profiles == (["intake"] if manual == "automatic" else ["silaoshi"]))
                cutoff = route.get("created_after_ms")
                if manual == "automatic":
                    require(type(cutoff) is int and cutoff >= 1_700_000_000_000)
                self.internal_routes[logical_name] = cutoff
            else:
                require(self.gateway is None and manual != "automatic")
            if manual:
                self.manual_routes[logical_name] = manual
        if self.gateway is not None:
            require(len({route[:2] for route in self.routes.values()}) == 1)
        for target in self.manual_routes:
            destination = self.routes[target][:2]
            require(all(name in self.manual_routes for name, route in self.routes.items() if route[:2] == destination))

    def manual_route(self, target):
        return self.manual_routes.get(target)

    def target_binding(self, logical_name, profile):
        route = self.routes.get(logical_name)
        if route is None or profile not in route[2]:
            return None
        return route[0], route[1]

    def __call__(self, target, part, content, attempt_id):
        require(target in self.routes and part in ("image", "text", "photo"), "permission_denied")
        if self.gateway is not None:
            return self.send_gateway(target, part, content)
        _, chat_id, _, programs = self.routes[target]
        script, approved = programs["image" if part == "photo" else part]
        require(not script.is_symlink() and hashlib.sha256(script.read_bytes()).hexdigest() == approved,
                "incomplete_configuration")
        command = [self.python, str(script), "--chat-id", chat_id]
        # Preserve the independently approved parts. The image has no caption; the
        # text program receives the exact approved body through its private file input.
        if part in ("image", "photo"):
            require(isinstance(content, Path) and content.is_absolute() and not content.is_symlink(), "artifact_conflict")
            if part == "photo":
                require(self.manual_route(target) == "requested_media", "permission_denied")
                size = content.stat().st_size
                require(size > 0, "artifact_conflict")
                check_wecom_photo_size(size)
            else:
                png_hash(content)
            command.extend(["--caption", "", str(content)])
            result = self._execute(command)
        else:
            require(isinstance(content, str) and 0 < len(content) <= 8192 and "\x00" not in content,
                    "artifact_conflict")
            with tempfile.NamedTemporaryFile(prefix="welcome-body-", mode="w", encoding="utf-8") as text_file:
                text_file.write(content)
                text_file.flush()
                command.extend(["--bypass-filter", "--file", text_file.name])
                result = self._execute(command, text_receipt=True)
        diagnostics = result.stderr or b""
        require(result.returncode == 0 and len(result.stdout) + len(diagnostics) <= 65536, "operation_unavailable")
        if part in ("image", "photo"):
            receipt = json.loads(result.stdout)
            require(isinstance(receipt, dict) and receipt.get("ok") is True and receipt.get("chat_id") == chat_id,
                    "operation_unavailable")
            message_id = receipt.get("message_id")
        else:
            lines = [line for output in (result.stdout, diagnostics)
                     for line in output.decode("utf-8").splitlines() if line.startswith("[wecom_delivery] sent")]
            require(len(lines) == 1, "operation_unavailable")
            match = re.fullmatch(r"\[wecom_delivery\] sent chat_id=(\S+) message_id=(\S+)", lines[0])
            require(match is not None and match[1] == chat_id, "operation_unavailable")
            message_id = match[2]
        require(type(message_id) in (int, str) and valid_id(str(message_id), r"[A-Za-z0-9_:.@+=/-]{1,256}")
                and str(message_id).lower() not in {"0", "-1", "none", "null", "false", "undefined"},
                "operation_unavailable")
        return str(message_id)

    def send_gateway(self, target, part, content):
        require(target in self.internal_routes and gateway_part_allowed(target, part), "permission_denied")
        chat = self.routes[target][1]
        if part == "text":
            require(isinstance(content, str) and 0 < len(content) <= 8192 and "\x00" not in content)
            data = content.encode()
        else:
            require(isinstance(content, Path) and content.is_absolute() and not content.is_symlink())
            if part == "image":
                png_hash(content)
            check_wecom_photo_size(content.stat().st_size)
            data = content.read_bytes()
        header = {"target": target, "chat": chat, "part": part, "size": len(data)}
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(95)
            sock.connect(self.gateway["socket"])
            require(peer_uid(sock) == self.gateway["uid"], "permission_denied")
            sock.sendall(json.dumps(header).encode() + b"\n" + data)
            with sock.makefile("rb") as stream:
                receipt = unique_json(stream.readline(1024))["receipt"]
        require(valid_id(receipt, r"[A-Za-z0-9_:.@+=/-]{1,256}"), "operation_unavailable")
        return receipt

    @staticmethod
    def _execute(command, *, text_receipt=False):
        return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE if text_receipt else subprocess.DEVNULL, check=False, timeout=90)



def build_adapters(config):
    store = FeishuWelcomeStore(config["feishu"])
    sender = RegisteredWeComSender(config.get("wecom"))
    if sender.internal_routes:
        require(store.hermes_home is not None)
    return store, store.render, sender
