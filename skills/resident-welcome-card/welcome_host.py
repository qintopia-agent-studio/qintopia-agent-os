"""Local socket host for the shared welcome-card service. Run from an immutable release."""

import argparse
import json
import os
from pathlib import Path
import socketserver
from uuid import UUID

from profile_access import FRAME_LIMIT, ProfileGrant, arguments, peer_uid, private_file, unique_json
from service import WelcomeError


def reply_error(code):
    if code == "photo_too_large":
        return {"ok": False, "error": code, "message": "原照片超过 10 MiB，本次已停止发送。"}
    messages = {
        "unique_application_required": "未找到唯一申请，请提供具体的入住申请链接。",
        "consent_required": "申请人未同意展示，已停止制卡和发图。",
        "case_not_ready": "入住申请关联尚未核实，请先核对申请。",
        "operation_unavailable": "暂时无法办理欢迎卡，请先核对飞书和渠道状态。",
        "attachment_needs_review": "已有附件需要核对，本次未重复上传。",
    }
    return {"ok": False, "error": code, **({"message": messages[code]} if code in messages else {})}


class WelcomeHost:
    def __init__(self, grants_file, service):
        self.grants_file = grants_file
        self.service = service

    def assigned(self, profile, application_ref, notice=False):
        operation = "notice_assignment" if notice else "profile_assignment"
        result = self.service.ledger.step(operation, record=application_ref, profile=profile)
        return isinstance(result, dict) and result.get("assigned") is True

    def invoke(self, request, uid):
        if (not isinstance(request, dict) or set(request) != {"version", "profile", "token", "turn", "arguments"}
                or type(request["version"]) is not int or request["version"] != 1):
            return reply_error("invalid_envelope")
        try:
            data = arguments(request["arguments"])
            grant = ProfileGrant(self.grants_file, uid, request["profile"], request["token"], request["turn"], self.assigned)
            if data["application_ref"].startswith("name:"):
                subject = data["application_ref"][5:]
                record = grant.resolve_name(subject, data["target"], self.service.provider)
                if not record:
                    return reply_error("unique_application_required")
                data["application_ref"] = record
                grant.subject = subject
            grant(data["application_ref"])
            result = self.service.process(**data, authorize=grant)
            grant(data["application_ref"])
        except PermissionError:
            return reply_error("not_authorized")
        except WelcomeError as error:
            return reply_error(error.code)
        except ValueError:
            return reply_error("invalid_arguments")
        if not isinstance(result, dict) or not {"card_status", "delivery_status"} <= result.keys():
            return reply_error("host_result_unconfirmed")
        if result["card_status"] not in ("stored", "not_requested") or result["delivery_status"] not in (
                "not_requested", "not_authorized", "awaiting_approval", "unknown", "sent", "partially_sent",
                "partially_sent_awaiting_approval", "failed", "needs_review"):
            return reply_error("host_result_unconfirmed")
        public = {"card_status": result["card_status"], "delivery_status": result["delivery_status"]}
        artifact = result.get("artifact_ref")
        if artifact is not None:
            try:
                public["artifact_ref"] = str(UUID(artifact))
            except (ValueError, TypeError, AttributeError):
                return reply_error("host_result_unconfirmed")
        return {"ok": True, "result": public}


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(5)
        try:
            raw = self.rfile.readline(FRAME_LIMIT + 1)
            if len(raw) > FRAME_LIMIT or not raw.endswith(b"\n"):
                response = reply_error("invalid_envelope")
            else:
                response = self.server.host.invoke(unique_json(raw), peer_uid(self.connection))
        except (ValueError, TypeError, UnicodeError, RecursionError):
            response = reply_error("invalid_envelope")
        except Exception:
            # A dependency may fail after committing an action. Keep paths, credentials
            # and provider messages off the model interface and never replay here.
            response = reply_error("host_result_unconfirmed")
        try:
            self.wfile.write(json.dumps(response).encode() + b"\n")
        except OSError:
            pass


class Server(socketserver.UnixStreamServer):
    request_queue_size = 16

    def __init__(self, socket_path, host):
        self.host = host
        self.path = Path(socket_path)
        super().__init__(str(self.path), Handler, bind_and_activate=False)
        try:
            self.server_bind()
            self.identity = self.path.lstat()
            os.chmod(self.path, 0o660)
            self.server_activate()
        except BaseException:
            self.server_close()
            raise

    def server_close(self):
        super().server_close()
        if hasattr(self, "identity"):
            try:
                if os.path.samestat(self.identity, self.path.lstat()):
                    self.path.unlink()
            except FileNotFoundError:
                pass


def main():
    from adapters import build_adapters
    from service import SidecarLedger, WelcomeCardService

    parser = argparse.ArgumentParser(description="Serve the shared welcome-card tool")
    parser.add_argument("--config", required=True, help="Absolute path of the host-private configuration")
    args = parser.parse_args()
    config = unique_json(private_file(args.config))
    socket_path = Path(config["socket"])
    parent = socket_path.parent.stat()
    if (not socket_path.is_absolute() or parent.st_uid != os.geteuid() or parent.st_mode & 0o022):
        raise ValueError("socket_directory_must_be_service_owned")
    os.umask(0o077)
    ledger = SidecarLedger(config["sidecar_binary"], environment=config["ledger_environment"])
    provider, renderer, sender = build_adapters(config["adapters"])
    service = WelcomeCardService(ledger, provider, renderer, sender, Path(config["spool_dir"]), config["template_version"])
    host = WelcomeHost(config["grants_file"], service)
    with Server(socket_path, host) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
