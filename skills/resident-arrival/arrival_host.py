"""Socket requests and bounded worker ticks share the same Profile authorization."""
import argparse
from collections import Counter
from arrival_access import TOKEN, host_frame
import json
import os
from pathlib import Path
import socketserver
import sys

from arrival_access import ArrivalError, FRAME_LIMIT, Grant, RouteNotAuthorized, arguments, peer_uid, private_file, unique_json
from arrival_service import ArrivalService, Ledger

PUBLIC_ERRORS = frozenset({"disabled", "invalid_request", "permission_denied", "case_or_route_not_ready",
                          "stay_not_applicable", "pms_refresh_required", "arrival_date_required", "changed_stay_requires_review",
                          "reservation_required", "direct_authority_required", "card_version_ambiguous", "source_changed",
                          "part_order_required", "card_readback_required", "target_not_authorized", "ledger_unavailable"})


class ArrivalHost:
    def __init__(self, grants_file, service):
        self.grants_file, self.service = grants_file, service

    def invoke(self, request, uid):
        if isinstance(request, dict) and set(request) == {"version", "operation", "profile", "token"}:
            if (type(request["version"]) is not int or request["version"] != 1 or request["operation"] != "tick"
                    or type(uid) is not int or not isinstance(request["token"], str) or not TOKEN.fullmatch(request["token"])):
                return {"ok": False, "error": "invalid_envelope"}
            try:
                grant = Grant(self.grants_file, request["profile"], uid, request["token"], worker=True)
                grant()
                results = self.once(grant)
                grant()
                counts = Counter(row["status"] for row in results)
                return {"ok": True, "result": {"counts": dict(counts)}}
            except PermissionError:
                return {"ok": False, "error": "not_authorized"}
            except Exception:
                return {"ok": False, "error": "host_result_unconfirmed"}
        if (not isinstance(request, dict) or set(request) != {"version", "profile", "token", "turn", "arguments"}
                or type(request["version"]) is not int or request["version"] != 1):
            return {"ok": False, "error": "invalid_envelope"}
        try:
            data = arguments(request["arguments"])
            grant = Grant(self.grants_file, request["profile"], uid, request["token"], request["turn"])
            result = self.service.process(**data, grant=grant)
            grant()
            return {"ok": True, "result": result}
        except PermissionError:
            return {"ok": False, "error": "not_authorized"}
        except ArrivalError as error:
            return {"ok": False, "error": error.code if error.code in PUBLIC_ERRORS else "host_result_unconfirmed"}
        except (ValueError, TypeError, KeyError):
            return {"ok": False, "error": "invalid_arguments"}
        except Exception:
            return {"ok": False, "error": "host_result_unconfirmed"}

    def once(self, scheduled_grant=None):
        profiles = [scheduled_grant()] if scheduled_grant else unique_json(private_file(self.grants_file))["profiles"]
        results = []
        for profile in profiles:
            grant = scheduled_grant or Grant(self.grants_file, profile, worker=True)
            try:
                grant()
            except PermissionError:
                continue
            cases = self.service.ledger.step("pending", profile=profile)["cases"]
            if not isinstance(cases, list) or len(cases) > 100:
                raise ArrivalError("ledger_unavailable")
            for case in cases:
                try:
                    arguments({"case_ref": case})
                    result = self.service.process(case, grant)
                    results.append({"case_ref": case, "status": result["status"]})
                except RouteNotAuthorized:
                    results.append({"case_ref": case, "status": "not_authorized"})
                except PermissionError:
                    results.append({"case_ref": case, "status": "not_authorized"})
                    break
                except ArrivalError as error:
                    results.append({"case_ref": case, "status": error.code if error.code in PUBLIC_ERRORS else "host_result_unconfirmed"})
                except Exception:
                    results.append({"case_ref": case, "status": "host_result_unconfirmed"})
        return results


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(5)
        try:
            raw = self.rfile.readline(FRAME_LIMIT + 1)
            if len(raw) > FRAME_LIMIT or not raw.endswith(b"\n"):
                raise ValueError
            response = self.server.host.invoke(unique_json(raw), peer_uid(self.connection))
        except Exception:
            response = {"ok": False, "error": "invalid_envelope"}
        try:
            self.wfile.write(json.dumps(response).encode() + b"\n")
        except OSError:
            pass


class Server(socketserver.UnixStreamServer):
    def __init__(self, path, host):
        self.host, self.path = host, Path(path)
        if not self.path.is_absolute():
            raise ValueError("absolute_socket_required")
        parent = self.path.parent.stat()
        if parent.st_uid != os.geteuid() or parent.st_mode & 0o022:
            raise ValueError("service_owned_directory_required")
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
    parser = argparse.ArgumentParser(description="办理受权的排房预告，不制作卡片")
    parser.add_argument("--config", required=True)
    parser.add_argument("--once", action="store_true", help="执行一次有界轮次，处理排房事项及已归档补卡")
    parser.add_argument("--request-tick", action="store_true", help="仅请求受权二花后台一轮；不加载渠道配置")
    args = parser.parse_args()
    config = unique_json(private_file(args.config))
    if args.request_tick:
        if args.once or set(config) != {"enabled", "socket", "server_uid", "credential_file"}:
            raise SystemExit(2)
        if config["enabled"] is not True:
            return
        reply = host_frame({"operation": "tick"}, "erhua", config["socket"], config["server_uid"], config["credential_file"])
        if reply.get("ok") is not True:
            raise SystemExit(1)
        counts = reply["result"]["counts"]
        if set(counts) - {"complete", "awaiting_card"}:
            raise SystemExit(3)
        return
    if (config.get("enabled") is not True
            or config.get("ledger_environment", {}).get("QINTOPIA_RESIDENT_ARRIVAL_MODE") != "live"):
        raise ArrivalError("disabled")
    os.umask(0o077)
    # This separate process imports the existing host-only adapters, not its tool or renderer.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "resident-welcome-card"))
    from adapters import FeishuWelcomeStore, RegisteredWeComSender
    provider = FeishuWelcomeStore(config["adapters"]["feishu"])
    sender = RegisteredWeComSender(config["adapters"]["wecom"])
    service = ArrivalService(Ledger(config["sidecar_binary"], config["ledger_environment"]), provider, sender, config["scratch_dir"], refresh_stale=True)
    host = ArrivalHost(config["grants_file"], service)
    if args.once:
        print(json.dumps({"results": host.once()}, ensure_ascii=False))
    else:
        with Server(config["socket"], host) as server:
            server.serve_forever()


if __name__ == "__main__":
    main()
