"""Isolated adapters used by shared workflow and gateway tests."""
import base64
import hashlib
import uuid


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+BhcAAAAAASUVORK5CYII=")


class MemoryProvider:
    def __init__(self):
        self.images = {}
        self.media = {}
        self.uploads = 0
        self.appends = 0
        self.sends = []
        self.sent_items = []
        self.consent = True

    def read(self, ref):
        return {"consent": self.consent, "revision": "1" * 64, "intake_field_hash": "2" * 64, "resource_sha256": "3" * 64}

    def matches_subject(self, subject, record):
        return subject == record

    def application_notice(self, record):
        return {"notice": "模拟申请通知", "welcome": "模拟原欢迎语", "consent": self.consent, "field_hash": "2" * 64}

    def source_photo(self, record, source, directory):
        out = directory / "photo.png"
        out.write_bytes(b"original simulated photo")
        return out

    def historical(self, ref, revision, template_version, destination, known_attachments=()):
        return None

    def render(self, ref, source, path):
        path.write_bytes(PNG)

    def upload_media(self, path, digest):
        self.uploads += 1
        self.media["simulated-attachment"] = (digest, path.read_bytes())
        return "simulated-attachment"

    def attach_media(self, ref, token, path):
        digest, raw = self.media[token]
        self.images[ref, digest] = raw
        self.appends += 1

    def reconcile(self, ref, digest, output, token_hash=None):
        if (ref, digest) in self.images and token_hash in (None, hashlib.sha256(b"simulated-attachment").hexdigest()):
            output.write_bytes(self.images[ref, digest])
            return "simulated-attachment"
        return None

    def target_binding(self, target, profile):
        return ("simulated", "approved-group")

    def manual_route(self, target):
        return None

    def __call__(self, target, part, content, attempt):
        self.sends.append(part)
        self.sent_items.append(content if isinstance(content, str) else content.read_bytes())
        return "receipt-" + attempt


class MemoryLedger:
    def __init__(self):
        self.work = str(uuid.uuid4())
        self.artifact = str(uuid.uuid4())
        self.digest = None
        self.status = "prepared"
        self.deliveries = {}
        self.message = None
        self.after_begin_send = lambda: None
        self.assignments = {("anan", "recExampleABC"), ("silaoshi", "recExampleABC")}

    def step(self, operation, **args):
        if operation in ("profile_assignment", "notice_assignment"):
            return {"assigned": (args["profile"], args["record"]) in self.assignments}
        if operation == "manual_context":
            text = self.message or args["manual"].get("native_message", {}).get("text")
            if args["manual"]["rule"] == "automatic":
                text = args["manual"]["message_id"]
            if text is None:
                raise PermissionError
            return {"text": text, "evidence": str(uuid.UUID(int=1)), "evidence_hash": hashlib.sha256(text.encode()).hexdigest(), "governed": False}
        if operation == "begin_manual":
            state = self.deliveries.get(args["part"], "started")
            return {"status": state, "attempt": str(uuid.uuid4()), "delivery_work": str(uuid.uuid4())}
        if operation == "finish_manual":
            self.deliveries[args["part"]] = args["outcome"]
            return {}
        if operation == "open":
            return {"work": self.work, "digest": self.digest, "upload_status": self.status}
        if operation == "register":
            self.digest = args["digest"]
            return {"upload_status": self.status}
        if operation == "begin_upload":
            self.status = "uploading"
            return {"started": True, "attempt":str(uuid.uuid4())}
        if operation == "cancel_unstarted_upload":
            self.status = "prepared"
            return {}
        if operation == "finish_upload":
            self.status = "registered"
            return {"artifact": self.artifact}
        if operation == "begin_send":
            self.after_begin_send()
            status = self.deliveries.get(args["part"], "started")
            return {"status": "started" if status == "not_sent" else status,
                    "attempt": str(uuid.uuid4()), "text": "模拟欢迎"}
        if operation == "finish_send":
            self.deliveries[args["part"]] = args["outcome"]
            return {}
        raise AssertionError(operation)
