"""Independent arrival grants. Card production grants are never consulted or changed."""
from contextlib import contextmanager
import errno
import fcntl
import hashlib
import hmac
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
import stat
from uuid import UUID

_SOURCE = Path(__file__).resolve().parents[1] / "resident-welcome-card" / "profile_access.py"
_spec = importlib.util.spec_from_file_location("_resident_arrival_shared_security", _SOURCE)
_shared = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_shared)
private_file, unique_json, peer_uid = _shared.private_file, _shared.unique_json, _shared.peer_uid
PROFILE, TOKEN = _shared.PROFILE, _shared.TOKEN
TOOL = "qintopia_resident_arrival"
FRAME_LIMIT = 8192
OUTLET_FRAME_SECONDS = 20
HOST_SECONDS = 300
# Stage, CDN request, callback, download and send (4 x 15 + 45), plus slack.
CHANNEL_SECONDS = 110
PUBLIC_ERRORS = frozenset({"disabled", "invalid_request", "permission_denied", "case_or_route_not_ready",
                          "stay_not_applicable", "pms_refresh_required", "arrival_date_required", "changed_stay_requires_review",
                          "reservation_required", "direct_authority_required", "card_version_ambiguous", "source_changed",
                          "arrival_phase_conflict", "welcome_rule_required", "current_target_membership_required",
                          "draft_unavailable", "part_order_required", "channel_not_committed", "card_readback_required", "target_not_authorized", "ledger_unavailable"})


class ArrivalError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class RouteNotAuthorized(PermissionError):
    pass


@contextmanager
def socket_directory(path):
    # Protect the gap between a bind and listen, and replacement vs. shutdown.
    # The lock is held only for local filesystem and nonblocking socket calls.
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        entry = os.fstat(fd)
        if entry.st_uid != os.geteuid() or entry.st_mode & 0o022:
            raise PermissionError("service_owned_directory_required")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def bind_listener(listener, path, backlog):
    with socket_directory(path):
        try:
            listener.bind(str(path))
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise
            prior = path.lstat()
            if not stat.S_ISSOCK(prior.st_mode) or prior.st_uid != os.geteuid() or prior.st_nlink != 1:
                raise
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                probe.setblocking(False)
                if probe.connect_ex(str(path)) != errno.ECONNREFUSED:
                    raise
            if not os.path.samestat(prior, path.lstat()):
                raise
            path.unlink()
            listener.bind(str(path))
        identity = path.lstat()
        os.chmod(path, 0o660)
        listener.listen(backlog)
        return identity


def remove_listener(path, identity):
    try:
        with socket_directory(path):
            if os.path.samestat(identity, path.lstat()):
                path.unlink()
    except (FileNotFoundError, BlockingIOError):
        # A competing start may already have reclaimed the closed socket.
        pass


# Ordinary prose such as "一起" contains a numeric ideograph in Python.
# Reject actual number strings and concrete addresses/dates in either layer.
HAN_DIGITS = "零一二三四五六七八九十百千万两"
NUMBER = re.compile(rf"[{HAN_DIGITS}][\s.、-]*[{HAN_DIGITS}栋楼号室年月日点层单元房]")


def valid_template(text):
    if not isinstance(text, str) or len(text) > 240 or not text.isprintable():
        return False
    if text.count("{name}") != 1 or text.count("{arrival}") != 1 or text.count("{about}") > 1:
        return False
    rest = text.replace("{name}", "").replace("{arrival}", "").replace("{about}", "").lower()
    return (bool(rest.strip()) and not NUMBER.search(rest)
            and not any((c.isnumeric() and c not in HAN_DIGITS) or c in "{}@:/" for c in rest)
            and not any(word in rest for word in ("微信", "手机", "电话", "证件", "房号", "http", "www.", "入住", "退房")))


def arguments(value):
    if not isinstance(value, dict) or set(value) != {"case_ref"} or not isinstance(value["case_ref"], str):
        raise ValueError("invalid_arguments")
    case = str(UUID(value["case_ref"]))
    if case != value["case_ref"]:
        raise ValueError("invalid_arguments")
    return {"case_ref": case}


def turn(value):
    keys = {"platform", "chat_type", "chat_id", "sender_id", "message_id"}
    if (not isinstance(value, dict) or set(value) != keys
            or value["platform"] not in ("qiwe", "wecom") or value["chat_type"] not in ("direct", "group")
            or any(not _shared.identifier(value[key]) for key in keys)):
        raise PermissionError("trusted_context_required")
    return value


class Grant:
    def __init__(self, path, profile, uid=None, token=None, context=None, *, worker=False):
        if not isinstance(profile, str) or not PROFILE.fullmatch(profile):
            raise PermissionError("not_authorized")
        if not worker and (type(uid) is not int or not isinstance(token, str) or not TOKEN.fullmatch(token)):
            raise PermissionError("not_authorized")
        self.path, self.profile, self.uid, self.worker = path, profile, uid, worker
        self.digest = hashlib.sha256(token.encode()).hexdigest() if token else None
        self.context = turn(context) if not worker else None

    def _profile_grants(self):
        try:
            root = unique_json(private_file(self.path))
            bindings = root["profiles"]
            value = bindings[self.profile]
            if value["enabled"] is not True or value.get("capability") != "resident_arrival.forward":
                raise PermissionError
            if self.worker:
                if value.get("worker_enabled") is not True:
                    raise PermissionError
                if self.uid is not None:
                    expected = value.get("scheduler_token_sha256")
                    if (type(value.get("scheduler_uid")) is not int or self.uid != value["scheduler_uid"]
                            or not self.digest or not isinstance(expected, str) or not hmac.compare_digest(expected, self.digest)
                            or any(p.get("token_sha256") == expected for p in bindings.values())
                            or any(p.get("scheduler_token_sha256") == expected for k, p in bindings.items() if k != self.profile)):
                        raise PermissionError
            else:
                if (type(value["peer_uid"]) is not int or value["peer_uid"] != self.uid
                        or not hmac.compare_digest(value["token_sha256"], self.digest)
                        or any(other.get("token_sha256") == self.digest for key, other in bindings.items() if key != self.profile)):
                    raise PermissionError
                if not any(all(rule.get(key) == self.context[key] for key in ("platform", "chat_type", "chat_id", "sender_id"))
                           for rule in value["operators"]):
                    raise PermissionError
            routes = value["routes"]
            if not isinstance(routes, dict) or not routes:
                raise PermissionError
            return value
        except (KeyError, TypeError, ValueError, OSError):
            raise PermissionError("not_authorized") from None

    def operator_route(self, sender):
        if self.worker or self.context["chat_type"] != "group":
            return None
        # Resolve from the authenticated turn and local allowlist, never
        # from the case or a model-provided target. No ambiguous binding.
        matches = []
        for building, target in self._profile_grants()["routes"].items():
            binding = sender.target_binding(target, self.profile)
            if binding and binding[1] == self.context["chat_id"] and sender.manual_route(target) is None:
                matches.append({"target": target, "building": building,
                                "namespace": binding[0], "conversation": binding[1]})
        if len(matches) != 1:
            raise RouteNotAuthorized("not_authorized")
        return matches[0]

    def __call__(self, building=None, target=None, *, formal=False, conversation=None):
        value = self._profile_grants()
        routes = value["routes"]
        if building is not None and (building not in routes or routes[building] != target):
            raise RouteNotAuthorized("not_authorized")
        if (building is not None and not self.worker and self.context["chat_type"] == "group"
                and self.context["chat_id"] != conversation):
            raise RouteNotAuthorized("not_authorized")
        if formal:
            allowed = value.get("formal_routes")
            if (self.profile != "erhua" or not isinstance(allowed, dict) or not building or not target
                    or allowed.get(building) != target):
                raise RouteNotAuthorized("not_authorized")
        return self.profile


def request_host(data, profile, context, *, socket_path, server_uid, credential_file):
    arguments(data)
    turn(context)
    reply = host_frame({"turn": context, "arguments": data}, profile, socket_path, server_uid, credential_file)
    # Return only the contract of this action. Tick summaries and arbitrary
    # host text must never reach the model as a confirmed delivery.
    if reply["ok"] is False:
        if (set(reply) == {"ok", "error"} and isinstance(reply["error"], str)
                and reply["error"] in PUBLIC_ERRORS | {"invalid_envelope", "invalid_arguments", "not_authorized"}):
            return reply
        raise ValueError("host_result_unconfirmed")
    result = reply.get("result")
    if (set(reply) != {"ok", "result"} or not isinstance(result, dict)
            or set(result) - {"phase", "status", "parts", "formal_status"} or not {"phase", "status", "parts"} <= set(result) or result["phase"] not in ("preview", "formal")):
        raise ValueError("host_result_unconfirmed")
    parts = result["parts"]
    if (not isinstance(parts, dict) or set(parts) - {"image", "text"}
            or any(state not in ("sent", "sending", "unknown", "prepared") for state in parts.values())):
        raise ValueError("host_result_unconfirmed")
    status = result["status"]
    done = parts == {"text": "sent", "image": "sent"}
    if "formal_status" in result and (not done or result["phase"] != "preview"
                                      or result["formal_status"] != "membership_pending"):
        raise ValueError("host_result_unconfirmed")
    if (status not in ("complete", "unknown", "awaiting_card", "awaiting_approval")
            or (status == "complete") != done
            or (status == "awaiting_approval" and result["phase"] != "formal")
            or (status != "unknown" and any(v in ("unknown", "sending") for v in parts.values()))):
        raise ValueError("host_result_unconfirmed")
    return reply


def host_frame(body, profile, socket_path, server_uid, credential_file):
    token = private_file(credential_file, limit=65).decode("ascii").rstrip("\n")
    if not TOKEN.fullmatch(token) or not os.path.isabs(socket_path):
        raise ValueError("invalid_host_config")
    request = {**body, "version": 1, "profile": profile, "token": token}
    frame = json.dumps(request).encode() + b"\n"
    if len(frame) > FRAME_LIMIT:
        raise ValueError("invalid_arguments")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(HOST_SECONDS)
        sock.connect(socket_path)
        if peer_uid(sock) != server_uid:
            raise PermissionError("host_identity_mismatch")
        sock.sendall(frame)
        if "arguments" in body:
            # A single manual request can finish a late preview and then
            # handle a formal pair. Budget preparation and two outlet
            # handoffs per phase without changing any delivery lease.
            sock.settimeout(2 * (HOST_SECONDS + 2 * HOST_SECONDS))
        with sock.makefile("rb") as stream:
            response = stream.readline(FRAME_LIMIT + 1)
    if len(response) > FRAME_LIMIT or not response.endswith(b"\n"):
        raise ValueError("host_result_unconfirmed")
    value = unique_json(response)
    if not isinstance(value, dict) or type(value.get("ok")) is not bool:
        raise ValueError("host_result_unconfirmed")
    return value


def qiwe_targets(config):
    targets = config["targets"]
    if not isinstance(targets, dict) or not targets:
        raise ValueError("invalid_targets")
    routes = {}
    for key, spec in targets.items():
        if (not isinstance(key, str) or str(UUID(key)) != key or not isinstance(spec, dict)
                or set(spec) != {"namespace", "conversation_ref"}
                or not _shared.identifier(spec["namespace"]) or not _shared.identifier(spec["conversation_ref"])):
            raise ValueError("invalid_target")
        routes[key] = (spec["namespace"], spec["conversation_ref"])
    if len({chat for _, chat in routes.values()}) != len(routes):
        raise ValueError("duplicate_target")
    return routes


def confirmed_receipt(value):
    if (not _shared.identifier(value) or any(c.isspace() for c in value)
            or len(value.encode()) > 240 or value.startswith("-")
            or value.lower() in ("0", "null", "none", "false", "undefined")):
        raise ValueError("receipt_required")
    return value
