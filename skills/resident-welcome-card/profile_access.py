"""Shared welcome-card request validation and live, per-profile grant checks."""

import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import socket
import stat
import struct


TOOL = "qintopia_welcome_card"
FRAME_LIMIT = 8192
GATEWAY_HEADER_LIMIT = 1024
GATEWAY_RULES = {"internal-auto": "automatic", "internal-ops": "operations", "internal-media": "requested_media"}
PROFILE = re.compile(r"[a-z][a-z0-9_-]{0,63}\Z")
APPLICATION = re.compile(r"rec[A-Za-z0-9]{1,100}\Z")
TOKEN = re.compile(r"[0-9a-f]{64}\Z")


def private_file(path, *, limit=262144):
    """Open the current owner-controlled regular file, including after atomic replacement."""
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("private_file_required")
    directory = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
            info = os.fstat(directory)
            sticky_root = info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX)
            if info.st_uid not in {0, os.geteuid()} or (info.st_mode & 0o022 and not sticky_root):
                raise ValueError("private_file_required")
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid not in {0, os.geteuid()}
                    or info.st_mode & 0o077 or info.st_nlink != 1 or info.st_size > limit):
                raise ValueError("private_file_required")
            data = stream.read(limit + 1)
            if len(data) > limit:
                raise ValueError("private_file_required")
            return data
    finally:
        os.close(directory)


def unique_json(data):
    def pairs(items):
        obj = dict(items)
        if len(obj) != len(items):
            raise ValueError("duplicate_key")
        return obj
    return json.loads(data, object_pairs_hook=pairs)


def peer_uid(sock):
    if hasattr(socket, "SO_PEERCRED"):
        raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        return struct.unpack("3i", raw)[1]
    # macOS/BSD provides the same kernel identity through getpeereid(3).
    import ctypes
    uid = ctypes.c_uint()
    gid = ctypes.c_uint()
    if ctypes.CDLL(None).getpeereid(sock.fileno(), ctypes.byref(uid), ctypes.byref(gid)):
        raise PermissionError("profile_not_authorized")
    return uid.value


def identifier(value):
    return isinstance(value, str) and 1 <= len(value) <= 240 and all(c.isprintable() for c in value)


def gateway_part_allowed(target, part):
    if not isinstance(target, str) or target not in GATEWAY_RULES:
        return False
    return part in (("image", "photo") if GATEWAY_RULES[target] == "requested_media" else ("text", "image"))


def arguments(value):
    if not isinstance(value, dict) or set(value) - {"application_ref", "mode", "target"}:
        raise ValueError("invalid_arguments")
    ref = value.get("application_ref")
    mode = value.get("mode", "card_only")
    named = isinstance(ref, str) and ref.startswith("name:") and identifier(ref[5:]) and len(ref) <= 85
    if not isinstance(ref, str) or not (APPLICATION.fullmatch(ref) or named) or mode not in ("card_only", "send_if_allowed"):
        raise ValueError("invalid_arguments")
    target = value.get("target")
    if (mode == "card_only" and "target" in value) or (
            mode == "send_if_allowed" and (not identifier(target) or len(target) > 80)):
        raise ValueError("invalid_arguments")
    return {"application_ref": ref, "mode": mode, "target": target}


def manual_request(text, rule):
    """Match a single directive in the authenticated incoming message, before resolving its subject."""
    if not isinstance(text, str) or len(text) > 1000:
        return None
    text = re.sub(r"^(?:@(?:四老师|岸岸)\s*)?(?:麻烦|请)?(?:帮我)?\s*", "", text.strip()).rstrip("。！!")
    subject = r"([^\s，。？！；,;「」]{1,300}?)"
    card = r"(?:入住)?(?:欢迎卡片|欢迎卡|成员卡片|小卡片|卡片)"
    if rule == "operations":
        text, no_send = re.subn(r"\s*[，,]?\s*(?:先|暂时)?(?:不要|不用|别|不)(?:发送|发群|发)\s*$", "", text)
        text, only = re.subn(r"^(?:只|仅)(?=给|为|制|做|重做|重新|归档|保存)", "", text)
        action = "archive" if no_send or only else "image"
        make = r"(?:制作|做|制|重做|重新制作|重新做)"
        # An unseparated 张 before a name can be the surname. Never strip it to match a shorter name.
        quantity = r"(?:一张|个|张(?=\s|rec[A-Za-z0-9]+的|https://))?"
        forms = [(rf"(?:给|为)\s*{subject}\s*{make}(?:一张|个|张)?{card}", action),
                 (rf"{make}{quantity}\s*{subject}\s*的{card}", action),
                 (rf"(?:制作|做){card}\s+{subject}", action),
                 (rf"(?:归档|保存)\s*{subject}\s*的{card}", "archive")]
    elif rule == "requested_media":
        forms = [(rf"(?:给我|发我|发一下|发|看一下|看看|要)\s*{subject}\s*的{item}", part)
                 for item, part in ((card, "image"), ("(?:原)?照片", "photo"))]
        forms.append((rf"做一下啊?\s*{subject}\s*的{card}", "image"))
    else:
        return None
    for pattern, part in forms:
        match = re.fullmatch(pattern, text)
        if match:
            return part, match[1]
    return None


def validate_turn(context):
    keys = {"platform", "chat_type", "chat_id", "sender_id", "message_id"}
    if (not isinstance(context, dict) or set(context) - {"native_message"} != keys
            or not all(identifier(context[key]) for key in keys)
            or context["platform"] not in ("wecom", "qiwe", "workflow")
            or context["chat_type"] not in ("direct", "group", "task")
            or (context["platform"] == "workflow") != (context["chat_type"] == "task")):
        raise PermissionError("trusted_context_required")
    if "native_message" in context:
        native = context["native_message"]
        if (context["platform"] != "wecom" or not isinstance(native, dict) or set(native) != {"text", "observed", "id"}
                or not isinstance(native["text"], str) or not 0 < len(native["text"]) <= 1000
                or type(native["observed"]) is not int or not isinstance(native["id"], str)
                or not re.fullmatch(r"[0-9a-f-]{36}", native["id"])):
            raise PermissionError("trusted_context_required")
    return context


class ProfileGrant:
    """The server constructs this callback using kernel peer identity and a private credential."""

    def __init__(self, grants_file, uid, profile, token, context, assignment):
        if (not isinstance(profile, str) or not PROFILE.fullmatch(profile)
                or not isinstance(token, str) or not TOKEN.fullmatch(token)):
            raise PermissionError("profile_not_authorized")
        self.path = grants_file
        self.uid = uid
        self.profile = profile
        self.digest = hashlib.sha256(token.encode("ascii")).hexdigest()
        self.context = validate_turn(context)
        self.assignment = assignment
        self.authorization = None
        self.manual_delivery = None
        self.manual_target = None
        self.named_instruction = None

    def resolve_name(self, subject, target, provider):
        # No directory searches on behalf of a model without a bound native request.
        origin = self.context.get("native_message", {})
        text = origin.get("text", "")
        if (self.profile != "silaoshi" or not subject.strip() or text.count(subject) != 1
                or self.context["platform"] != "wecom"):
            raise PermissionError
        self._check(None, target, lookup=True)
        instruction = manual_request(text, self.manual_delivery)
        if instruction is None or instruction[1] != subject:
            raise PermissionError
        self.named_instruction = instruction
        return provider.resolve_subject(subject)

    def __call__(self, application_ref, target=None):
        return self._check(application_ref, target)

    def _check(self, application_ref, target, lookup=False):
        try:
            config = unique_json(private_file(self.path))
            bindings = config["profiles"]
            binding = bindings[self.profile]
            scope = binding["application_scope"]
            delivery = binding["delivery"]
            if scope not in ("assigned_work", "registered_applications") or delivery not in ("card_only", "conditional"):
                raise ValueError
            owner = binding.get("assignment_profile", self.profile)
            if not isinstance(owner, str) or not PROFILE.fullmatch(owner):
                raise ValueError
            if self.profile in ("silaoshi", "anan") and (scope != "assigned_work" or owner != self.profile):
                raise PermissionError("profile_assignment_required")
            if (type(binding["peer_uid"]) is not int or binding["peer_uid"] != self.uid
                    or not hmac.compare_digest(binding["token_sha256"], self.digest)
                    or any(other["token_sha256"] == self.digest for key, other in bindings.items()
                           if key != self.profile)):
                raise PermissionError("profile_not_authorized")
            rules = binding["operators"]
            if not isinstance(rules, list):
                raise ValueError
            for rule in rules:
                if any(rule[key] != self.context[key] for key in ("platform", "chat_type", "chat_id", "sender_id")):
                    continue
                refs, targets = rule["applications"], rule["send_targets"]
                if not isinstance(refs, list) or not isinstance(targets, list):
                    raise ValueError
                if not lookup and application_ref not in refs and (scope != "assigned_work" or "*" not in refs):
                    continue
                if target is not None and (delivery != "conditional" or target not in targets):
                    continue
                manual = rule.get("manual_delivery")
                if rule.get("automatic") is True:
                    if (manual or scope != "assigned_work" or owner != "silaoshi" or self.profile != "intake"
                            or self.context["platform"] != "workflow" or len(targets) != 1
                            or not re.fullmatch(r"intake:[a-f0-9]{64}", self.context["message_id"])):
                        raise PermissionError
                    manual = "automatic"
                elif manual is not None and (manual not in ("operations", "requested_media")
                        or len(targets) != 1 or not identifier(targets[0]) or len(targets[0]) > 80
                        or self.context["platform"] not in ("wecom", "qiwe")
                        or (manual == "requested_media" and self.context["chat_type"] != "group")):
                    raise PermissionError("invalid_manual_rule")
                manual_target = targets[0] if manual else None
                if lookup and (manual not in ("operations", "requested_media") or not refs
                               or (not target and manual != "operations")):
                    raise PermissionError
                if scope == "assigned_work":
                    # Pin the grant during name lookup. Check assignment as soon as the record is known.
                    if not lookup:
                        assigned = (self.assignment(owner, application_ref, notice=True) if manual in ("operations", "automatic")
                                    else self.assignment(owner, application_ref))
                        if assigned is not True:
                            raise PermissionError("application_not_assigned")
                    authorization = {"scope": scope, "owner": owner}
                else:
                    authorization = {"scope": scope, "record": application_ref}
                # A live policy change can stop this request. It cannot substitute
                # another owner's assignment or a different kind of grant mid-action.
                if self.authorization is None:
                    self.authorization = authorization
                    self.manual_delivery = manual
                    self.manual_target = manual_target
                elif (self.authorization != authorization or self.manual_delivery != manual
                        or self.manual_target != manual_target):
                    raise PermissionError("application_scope_changed")
                return self.profile, authorization
        except PermissionError:
            raise PermissionError("profile_not_authorized") from None
        except (KeyError, TypeError, ValueError, OSError):
            raise PermissionError("profile_not_authorized") from None
        raise PermissionError("send_not_authorized" if target is not None else "application_not_authorized")


def request_host(data, profile, turn, *, socket_path, server_uid, credential_file):
    """Send a single request to the pinned Unix service. Never replay an uncertain write."""
    arguments(data)
    token = private_file(credential_file, limit=65).decode("ascii").rstrip("\n")
    if not TOKEN.fullmatch(token) or not os.path.isabs(socket_path):
        raise ValueError("invalid_host_config")
    request = {"version": 1, "profile": profile, "token": token, "turn": turn, "arguments": data}
    frame = json.dumps(request, ensure_ascii=False).encode() + b"\n"
    if len(frame) > FRAME_LIMIT:
        raise ValueError("invalid_arguments")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(120)
        sock.connect(socket_path)
        if peer_uid(sock) != server_uid:
            raise PermissionError("host_identity_mismatch")
        sock.sendall(frame)
        with sock.makefile("rb") as stream:
            response = stream.readline(FRAME_LIMIT + 1)
    if len(response) > FRAME_LIMIT or not response.endswith(b"\n"):
        raise ValueError("host_result_unconfirmed")
    result = unique_json(response)
    if not isinstance(result, dict) or type(result.get("ok")) is not bool:
        raise ValueError("host_result_unconfirmed")
    return result
