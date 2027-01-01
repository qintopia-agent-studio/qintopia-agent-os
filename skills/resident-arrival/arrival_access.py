"""Independent arrival grants. Card production grants are never consulted or changed."""
import hashlib
import hmac
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
from uuid import UUID

_SOURCE = Path(__file__).resolve().parents[1] / "resident-welcome-card" / "profile_access.py"
_spec = importlib.util.spec_from_file_location("_resident_arrival_shared_security", _SOURCE)
_shared = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_shared)
private_file, unique_json, peer_uid = _shared.private_file, _shared.unique_json, _shared.peer_uid
PROFILE, TOKEN = _shared.PROFILE, _shared.TOKEN
TOOL = "qintopia_resident_arrival"
FRAME_LIMIT = 8192


class ArrivalError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class RouteNotAuthorized(PermissionError):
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

    def __call__(self, building=None, target=None):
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
            if building is not None and (building not in routes or routes[building] != target):
                raise RouteNotAuthorized("not_authorized")
            return self.profile
        except RouteNotAuthorized:
            raise
        except (KeyError, TypeError, ValueError, OSError):
            raise PermissionError("not_authorized") from None


def request_host(data, profile, context, *, socket_path, server_uid, credential_file):
    arguments(data)
    turn(context)
    return host_frame({"turn": context, "arguments": data}, profile, socket_path, server_uid, credential_file)


def host_frame(body, profile, socket_path, server_uid, credential_file):
    token = private_file(credential_file, limit=65).decode("ascii").rstrip("\n")
    if not TOKEN.fullmatch(token) or not os.path.isabs(socket_path):
        raise ValueError("invalid_host_config")
    request = {**body, "version": 1, "profile": profile, "token": token}
    frame = json.dumps(request).encode() + b"\n"
    if len(frame) > FRAME_LIMIT:
        raise ValueError("invalid_arguments")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(300)
        sock.connect(socket_path)
        if peer_uid(sock) != server_uid:
            raise PermissionError("host_identity_mismatch")
        sock.sendall(frame)
        with sock.makefile("rb") as stream:
            response = stream.readline(FRAME_LIMIT + 1)
    if len(response) > FRAME_LIMIT or not response.endswith(b"\n"):
        raise ValueError("host_result_unconfirmed")
    value = unique_json(response)
    if not isinstance(value, dict) or type(value.get("ok")) is not bool:
        raise ValueError("host_result_unconfirmed")
    return value
