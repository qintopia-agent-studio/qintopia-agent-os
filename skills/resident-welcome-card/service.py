"""One welcome-card operation. Only the protected host constructs these adapters."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
from uuid import UUID

from profile_access import manual_request, private_file, unique_json


MAX_CARD_BYTES = 10 * 1024 * 1024
PUBLIC_ERRORS = frozenset({
    "invalid_request", "before_cutover", "permission_denied", "case_not_ready", "scope_unavailable",
    "source_changed", "consent_required", "ledger_unavailable", "renderer_unavailable",
    "attachment_needs_review", "upload_unconfirmed", "artifact_conflict", "attachment_permission_required",
    "approval_required", "operation_unavailable", "incomplete_configuration", "photo_too_large",
})


class WelcomeError(ValueError):
    def __init__(self, code):
        self.code = code if code in PUBLIC_ERRORS else "operation_unavailable"
        super().__init__(self.code)


class PhotoTooLarge(WelcomeError):
    """The original photo exceeded the limit before the channel was invoked."""
    def __init__(self):
        super().__init__("photo_too_large")


class SidecarLedger:
    """The service user owns the privileged DB connection; clients never receive it."""
    def __init__(self, binary, environment=None):
        self.binary = Path(binary)
        if not self.binary.is_absolute():
            raise WelcomeError("incomplete_configuration")
        self.environment = dict(environment or {})

    def step(self, operation, **arguments):
        try:
            result = subprocess.run(
                [str(self.binary), "shared-welcome-card-ledger"], cwd="/",
                input=json.dumps({"operation": operation, **arguments}, allow_nan=False).encode(),
                capture_output=True, env=self.environment, timeout=30, check=False,
            )
            if result.returncode or len(result.stdout) > 65536:
                raise WelcomeError("ledger_unavailable")
            reply = json.loads(result.stdout)
            if not reply["ok"]:
                raise WelcomeError(reply["error"])
            return reply["result"]
        except (OSError, subprocess.TimeoutExpired, KeyError, json.JSONDecodeError) as error:
            raise WelcomeError("ledger_unavailable") from error


def png_hash(path):
    size = path.stat().st_size
    if not 8 < size <= MAX_CARD_BYTES:
        raise WelcomeError("artifact_conflict")
    with path.open("rb") as stream:
        raw = stream.read(MAX_CARD_BYTES + 1)
    if len(raw) != size or not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise WelcomeError("artifact_conflict")
    return hashlib.sha256(raw).hexdigest()


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


class MediaReceipt:
    """Durable while an uploaded Feishu material is waiting for its original cell."""
    def __init__(self, png, scratch, args, digest):
        self.path = png.with_suffix(".media.json")
        self.scratch = scratch
        self.scope = {key: args[key] for key in ("work", "record", "resource", "material", "template")}
        self.scope["digest"] = digest

    def read(self, recovery=None):
        try:
            value = unique_json(private_file(self.path, limit=4096))
            if recovery:
                # Only the original material and template may differ from
                # today's source. Work, record, resource and PNG must match.
                template = value["scope"]["template"]
                if (not isinstance(template, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", template)
                        or hashlib.sha256(template.encode()).hexdigest() != recovery["receipt_template_hash"]):
                    raise ValueError
                self.scope.update(material=recovery["receipt_material"], template=template)
            if (value["scope"] != self.scope or value["state"] not in ("ready", "submitted")
                    or not isinstance(value["token"], str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", value["token"])):
                raise ValueError
            return value
        except FileNotFoundError:
            return None
        except (KeyError, TypeError, ValueError, OSError):
            raise WelcomeError("attachment_needs_review") from None

    def save(self, token, state):
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", token):
            raise WelcomeError("upload_unconfirmed")
        with tempfile.NamedTemporaryFile(mode="w", dir=self.scratch, delete=False) as staged:
            json.dump({"scope": self.scope, "token": token, "state": state}, staged)
            staged.flush()
            os.fsync(staged.fileno())
        os.replace(staged.name, self.path)
        sync_directory(self.path.parent)


class WelcomeCardService:
    def __init__(self, ledger, provider, renderer, sender, spool_dir, template_version):
        self.ledger = ledger
        self.provider = provider
        self.renderer = renderer
        self.sender = sender
        self.spool = Path(spool_dir)
        if not self.spool.is_absolute() or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", template_version):
            raise WelcomeError("incomplete_configuration")
        self.spool.mkdir(mode=0o700, exist_ok=True)
        st = self.spool.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o077:
            raise WelcomeError("incomplete_configuration")
        self.template = template_version
        # A killed worker can strand source photos and verified downloads. Only
        # remove scratch belonging to idle requests, never pending work UUID PNGs.
        for scratch in self.spool.glob("scratch-*"):
            key = scratch.name.removeprefix("scratch-")
            if re.fullmatch(r"[0-9a-f]{64}", key):
                with self.record_lock(key) as lock:
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        continue
                    if scratch.is_dir() and not scratch.is_symlink():
                        shutil.rmtree(scratch)

    def record_lock(self, key):
        fd = os.open(self.spool / (key + ".lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        return os.fdopen(fd, "rb")

    def process(self, application_ref, mode="card_only", target=None, authorize=None):
        if not (isinstance(application_ref, str) and re.fullmatch(r"rec[A-Za-z0-9]{1,100}", application_ref)
                and mode in ("card_only", "send_if_allowed") and callable(authorize)):
            raise WelcomeError("invalid_request")
        if ((mode == "card_only" and target is not None)
                or (mode == "send_if_allowed" and not (isinstance(target, str) and 0 < len(target) <= 80))):
            raise WelcomeError("invalid_request")
        profile, authorization = authorize(application_ref)
        if (not isinstance(profile, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", profile)
                or not isinstance(authorization, dict)):
            raise PermissionError("permission_denied")
        # Serialize local scratch use across workers, while Postgres fences remote effects.
        lock_key = hashlib.sha256(application_ref.encode()).hexdigest()
        with self.record_lock(lock_key) as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            authorize(application_ref)
            source = self.provider.read(application_ref)
            authorize(application_ref)
            args = {"record": application_ref, "profile": profile, "authorization": authorization, "material": source["revision"],
                    "field_hash": source["intake_field_hash"], "resource": source["resource_sha256"], "template": self.template}
            scratch = self.spool / ("scratch-" + lock_key)
            if scratch.exists():
                shutil.rmtree(scratch)
            scratch.mkdir(mode=0o700)
            try:
                downloaded = scratch / "verified.png"
                authorize(application_ref)
                rule = getattr(authorize, "manual_delivery", None)
                if rule is not None:
                    archive_only = mode == "card_only"
                    if archive_only and rule == "requested_media":
                        raise WelcomeError("permission_denied")
                    return self.manual_delivery(args, source, target or authorize.manual_target, rule,
                                                downloaded, authorize, archive_only=archive_only)
                if mode == "send_if_allowed" and self.sender and self.sender.manual_route(target) in ("operations", "requested_media", "automatic"):
                    raise WelcomeError("permission_denied")
                artifact, digest, token_hash = self.card(args, source, downloaded, authorize)
                authorize(application_ref)
                result = {"card_status": "stored", "artifact_ref": artifact, "delivery_status": "not_requested"}
                if mode == "send_if_allowed":
                    result["delivery_status"] = self.deliver(args, source, artifact, target, downloaded, digest, token_hash, authorize)
                authorize(application_ref)
                return result
            finally:
                shutil.rmtree(scratch)

    def card(self, args, source, downloaded, authorize):
        self.check_source(source)
        opened = self.ledger.step("open", **args)
        args["work"] = opened["work"]
        path = self.spool / (str(UUID(opened["work"])) + ".png")
        return self.archive(args["record"], source, args, opened, path, downloaded, authorize)

    def manual_delivery(self, args, source, target, rule, downloaded, authorize, *, archive_only):
        record = args["record"]
        authorize(record, target)
        binding = self.sender.target_binding(target, args["profile"]) if self.sender else None
        if (not binding or self.sender.manual_route(target) != rule
                or (rule == "requested_media" and binding[1] != authorize.context["chat_id"])):
            raise WelcomeError("permission_denied")
        automatic = rule == "automatic"
        internal = getattr(self.sender, "internal_routes", {})
        if target in internal:
            args["internal_only"] = True
        if automatic:
            if archive_only or target != "internal-auto" or target not in internal:
                raise WelcomeError("permission_denied")
            if not self.provider.created_after(record, internal[target]):
                raise WelcomeError("before_cutover")
        delivery = {**args, "target": target, "namespace": binding[0], "conversation": binding[1],
                    "manual": {**authorize.context, "rule": rule}}
        context = self.ledger.step("manual_context", **delivery)
        instruction = ("image", record) if automatic else manual_request(context["text"], rule)
        named = getattr(authorize, "named_instruction", None)
        if instruction is None or (named is not None and instruction != named):
            raise WelcomeError("approval_required")
        requested, subject = instruction
        if not self.provider.matches_subject(subject, record):
            raise WelcomeError("approval_required")
        if archive_only or requested == "archive":
            artifact, _, _ = self.card(args, source, downloaded, authorize)
            authorize(record, target)
            return {"card_status": "stored", "artifact_ref": artifact, "delivery_status": "not_requested"}
        delivery["evidence"] = context["evidence"]
        delivery["evidence_hash"] = context["evidence_hash"]
        notice = None
        result = {"card_status": "not_requested", "delivery_status": "not_requested"}
        if rule in ("operations", "automatic"):
            notice = self.provider.application_notice(record)
            if notice["field_hash"] != source["intake_field_hash"] or notice["consent"] != source["consent"]:
                raise WelcomeError("source_changed")
            parts = ("notice", "image", "text") if source["consent"] else ("notice",)
        else:
            self.check_source(source)
            parts = (requested,)
        if "image" in parts:
            artifact, digest, token_hash = self.card(args, source, downloaded, authorize)
            delivery.update(work=args["work"], artifact=artifact)
            result.update(card_status="stored", artifact_ref=artifact)

        def check():
            authorize(record, target)
            if (self.provider.read(record) != source or not self.provider.matches_subject(subject, record)
                    or (notice and self.provider.application_notice(record) != notice)):
                raise WelcomeError("source_changed")
            latest = self.ledger.step("manual_context", **delivery)
            if (latest["evidence"] != context["evidence"] or latest["evidence_hash"] != context["evidence_hash"]
                    or latest["governed"] != context["governed"]):
                raise WelcomeError("source_changed")
            authorize(record, target)

        for part in parts:
            check()
            if part == "image":
                found = self.provider.reconcile(record, digest, downloaded, token_hash)
                if not found or hashlib.sha256(found.encode()).hexdigest() != token_hash or png_hash(downloaded) != digest:
                    raise WelcomeError("attachment_needs_review")
                content, content_hash = downloaded, digest
            elif part == "photo":
                content = self.provider.source_photo(record, source, downloaded.parent)
                content_hash = hashlib.sha256(content.read_bytes()).hexdigest()
            else:
                content = notice["notice" if part == "notice" else "welcome"]
                content_hash = hashlib.sha256(content.encode()).hexdigest()
            if context["governed"] and part in ("image", "text"):
                common = {k: v for k, v in delivery.items() if k not in ("manual", "evidence", "evidence_hash")}
                status = self.deliver_part({**common, "part": part}, downloaded, lambda *_: check(),
                                           expected_text=content if part == "text" else None)
            else:
                action = {**delivery, "part": part, "content_hash": content_hash}
                started = self.ledger.step("begin_manual", **action)
                status = started["status"]
                if status == "started":
                    action["delivery_work"] = started["delivery_work"]
                    status = self.send_claimed(action, content, started["attempt"], check, "finish_manual")
            result["delivery_status"] = status
            if status != "sent":
                break
        authorize(record, target)
        return result

    @staticmethod
    def check_source(source):
        if source.get("consent") is not True:
            raise WelcomeError("consent_required")
        if any(not isinstance(source.get(key), str) or not re.fullmatch(r"[a-f0-9]{64}", source[key])
               for key in ("revision", "intake_field_hash", "resource_sha256")):
            raise WelcomeError("source_changed")

    def check_current(self, record, source, authorize, target=None):
        scope = (record,) if target is None else (record, target)
        authorize(*scope)
        fresh = self.provider.read(record)
        self.check_source(fresh)
        if any(fresh[k] != source[k] for k in ("revision", "intake_field_hash", "resource_sha256")):
            raise WelcomeError("source_changed")
        authorize(*scope)

    def archive(self, record, source, args, opened, path, downloaded, authorize):
        digest = opened.get("digest")
        token_hash = opened.get("token_hash")
        historical_token = None
        if digest is None:
            if not path.exists():
                evidence = self.provider.historical(record, source["revision"], self.template, downloaded,
                                                    known_attachments=opened.get("known_attachments", ()))
                if evidence is not None:
                    digest, historical_token = evidence
                    if not historical_token or not downloaded.is_file() or png_hash(downloaded) != digest:
                        raise WelcomeError("attachment_needs_review")
                    token_hash = hashlib.sha256(historical_token.encode()).hexdigest()
            if digest is None and not path.exists():
                # Interrupted rendering leaves no purported complete PNG at the stable path.
                with tempfile.TemporaryDirectory(dir=downloaded.parent) as temp:
                    image = Path(temp) / "render.png"
                    self.renderer(record, source, image)
                    png_hash(image)
                    with image.open("rb") as complete:
                        os.fsync(complete.fileno())
                    os.replace(image, path)
                    sync_directory(self.spool)
            if digest is None:
                digest = png_hash(path)
            self.check_current(record, source, authorize)
            opened = self.ledger.step("register", digest=digest, attachment=historical_token, **args)
        elif path.exists() and png_hash(path) != digest:
            raise WelcomeError("artifact_conflict")

        journal = MediaReceipt(path, downloaded.parent, args, digest)
        receipt_only = opened.get("receipt_only", False)
        pending = journal.read(opened if receipt_only else None)
        if receipt_only and (not opened.get("attempt") or not pending or pending["state"] != "submitted"):
            raise WelcomeError("attachment_needs_review")
        if pending and pending["state"] == "submitted":
            pending_hash = hashlib.sha256(pending["token"].encode()).hexdigest()
            if token_hash and token_hash != pending_hash:
                raise WelcomeError("artifact_conflict")
            token_hash = pending_hash
        self.check_current(record, source, authorize)
        found = self.provider.reconcile(record, digest, downloaded, token_hash)
        if receipt_only and found != pending["token"]:
            raise WelcomeError("attachment_needs_review")
        if historical_token is not None and found != historical_token:
            raise WelcomeError("attachment_needs_review")
        if not found:
            found = self.complete_attachment(record, source, args, opened, path, downloaded, digest,
                                             journal, pending, authorize)
        if (not found or (token_hash and hashlib.sha256(found.encode()).hexdigest() != token_hash)
                or not downloaded.is_file() or png_hash(downloaded) != digest):
            raise WelcomeError("upload_unconfirmed")
        # An upload receipt is evidence of an already verified
        # attachment. Bind it to the issuing attempt, never a new approval.
        attempt = opened.get("attempt") if args.get("internal_only") or receipt_only else None
        if not receipt_only:
            try:
                self.check_current(record, source, authorize)
            except WelcomeError as error:
                # The photo can change during the final attachment read without
                # changing intake fields. Retire only a verified original upload.
                if not attempt or error.code not in ("source_changed", "consent_required"):
                    raise
                pending = journal.read()
                if not pending or pending["state"] != "submitted" or pending["token"] != found:
                    raise WelcomeError("attachment_needs_review") from None
                receipt_only = True
        receipt = {"attempt": attempt} if attempt else {}
        if receipt_only:
            authorize(record)
            receipt.update(receipt_only=True)
            args = {**args, "field_hash": opened.get("receipt_field_hash") or args["field_hash"],
                    "material": pending["scope"]["material"], "template": pending["scope"]["template"]}
        result = self.ledger.step("finish_upload", digest=digest, attachment=found, **args, **receipt)
        if path.exists():
            if png_hash(path) != digest:
                raise WelcomeError("artifact_conflict")
            path.unlink()
        journal.path.unlink(missing_ok=True)
        if receipt_only or result.get("historical"):
            raise WelcomeError("source_changed")
        if attempt:
            self.check_current(record, source, authorize)
        return result["artifact"], digest, hashlib.sha256(found.encode()).hexdigest()

    def complete_attachment(self, record, source, args, opened, path, downloaded, digest, journal, pending, authorize):
        if not path.is_file() or opened["upload_status"] not in ("prepared", "uploading"):
            raise WelcomeError("attachment_needs_review")
        if pending is None:
            # A pre-upgrade or response-lost upload may already exist in Drive.
            if opened["upload_status"] != "prepared":
                raise WelcomeError("attachment_needs_review")
            self.check_current(record, source, authorize)
            claim = self.ledger.step("begin_upload", digest=digest, **args)
            if not claim["started"]:
                raise WelcomeError("upload_unconfirmed")
            if args.get("internal_only"):
                opened["attempt"] = claim["attempt"]
            try:
                authorize(record)
            except Exception:
                self.ledger.step("cancel_unstarted_upload", attempt=claim["attempt"], **args)
                raise
            try:
                token = self.provider.upload_media(path, digest)
            except Exception:
                raise WelcomeError("upload_unconfirmed") from None
            journal.save(token, "ready")
        else:
            if opened["upload_status"] != "uploading" or pending["state"] != "ready":
                raise WelcomeError("attachment_needs_review")
            token = pending["token"]

        self.check_current(record, source, authorize)
        journal.save(token, "submitted")
        try:
            self.provider.attach_media(record, token, path)
        except WelcomeError as error:
            if error.code == "attachment_permission_required":
                journal.save(token, "ready")
                raise
        except Exception:
            pass  # The field may already contain this material; verify it before returning.
        self.check_current(record, source, authorize)
        found = self.provider.reconcile(record, digest, downloaded, hashlib.sha256(token.encode()).hexdigest())
        if found != token:
            raise WelcomeError("upload_unconfirmed")
        return found

    def deliver(self, args, source, artifact, target, downloaded, digest, token_hash, authorize):
        record = args["record"]
        try:
            authorize(record, target)
        except PermissionError:
            return "not_authorized"
        binding = self.sender.target_binding(target, args["profile"]) if self.sender is not None else None
        if not binding:
            return "not_authorized"
        statuses = []
        for part in ("image", "text"):
            delivery = {**args, "artifact": artifact, "target": target, "namespace": binding[0],
                        "conversation": binding[1], "part": part}
            try:
                self.check_current(record, source, authorize, target)
                if part == "image":
                    token = self.provider.reconcile(record, digest, downloaded, token_hash)
                    if (not token or hashlib.sha256(token.encode()).hexdigest() != token_hash
                            or not downloaded.is_file() or png_hash(downloaded) != digest):
                        raise WelcomeError("attachment_needs_review")
                    authorize(record, target)
                statuses.append(self.deliver_part(delivery, downloaded, authorize))
            except PermissionError:
                statuses.append("not_authorized")
                break
            except WelcomeError as error:
                if error.code != "approval_required":
                    raise
                statuses.append("awaiting_approval")
        if "unknown" in statuses:
            return "unknown"
        if "needs_review" in statuses:
            return "needs_review"
        if statuses == ["sent", "sent"]:
            return "sent"
        if set(statuses) == {"sent", "awaiting_approval"}:
            return "partially_sent_awaiting_approval"
        if "sent" in statuses:
            return "partially_sent"
        if "not_authorized" in statuses:
            return "not_authorized"
        return "failed" if "failed" in statuses else "awaiting_approval"

    def deliver_part(self, delivery, downloaded, authorize, expected_text=None):
        # The transaction refreshes case, target, rule and approvals after the source read.
        started = self.ledger.step("begin_send", **delivery)
        if started["status"] != "started":
            return started["status"]
        content = downloaded if delivery["part"] == "image" else started["text"]
        attempt = started["attempt"]
        if expected_text is not None and expected_text != content:
            self.ledger.step("finish_send", attempt=attempt, outcome="not_sent", **delivery)
            return "awaiting_approval"
        return self.send_claimed(delivery, content, attempt, lambda: authorize(delivery["record"], delivery["target"]), "finish_send")

    def send_claimed(self, delivery, content, attempt, check, operation):
        try:
            check()
        except Exception:
            self.ledger.step(operation, attempt=attempt, outcome="not_sent", **delivery)
            raise
        try:
            transport = "text" if delivery["part"] == "notice" else delivery["part"]
            receipt = self.sender(delivery["target"], transport, content, attempt)
            if not isinstance(receipt, str) or not receipt:
                raise ValueError("missing_receipt")
            receipt_hash = hashlib.sha256(receipt.encode()).hexdigest()
        except PhotoTooLarge:
            self.ledger.step(operation, attempt=attempt, outcome="not_sent", **delivery)
            raise
        except Exception:
            self.ledger.step(operation, attempt=attempt, outcome="unknown", **delivery)
            return "unknown"
        self.ledger.step(operation, attempt=attempt, outcome="sent", receipt=receipt_hash, **delivery)
        return "sent"
