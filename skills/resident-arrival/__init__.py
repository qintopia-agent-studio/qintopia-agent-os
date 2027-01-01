"""Optional Hermes entrypoint; all identity comes from the active gateway context."""
import importlib.util
import json
import os
from contextvars import copy_context
from pathlib import Path

_spec = importlib.util.spec_from_file_location("_qintopia_resident_arrival_access", Path(__file__).with_name("arrival_access.py"))
access = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(access)


def enabled():
    return os.environ.get("QINTOPIA_RESIDENT_ARRIVAL_TOOL_ENABLE") == "1"


def current_turn():
    from gateway import session_context
    bound = copy_context()

    def current(key):
        variable = session_context._VAR_MAP.get("HERMES_SESSION_" + key)
        if variable is None or variable not in bound or not isinstance(bound[variable], str):
            raise PermissionError("trusted_context_required")
        return bound[variable]

    profile = current("PROFILE")
    if not profile:
        from hermes_cli.profiles import get_active_profile_name
        profile = get_active_profile_name()
    if not isinstance(profile, str) or not access.PROFILE.fullmatch(profile):
        raise PermissionError("trusted_context_required")
    platform = current("PLATFORM")
    conversation_type = session_context._VAR_MAP.get("HERMES_SESSION_CONVERSATION_TYPE")
    kind = current("CONVERSATION_TYPE") if platform == "qiwe" and conversation_type is not None and conversation_type in bound else current("CHAT_TYPE")
    kind = {"dm": "direct", "room": "group", "group_chat": "group"}.get(kind, kind)
    return profile, access.turn({"platform": platform, "chat_type": kind, "chat_id": current("CHAT_ID"),
                                 "sender_id": current("USER_ID"), "message_id": current("MESSAGE_ID")})


def handle(arguments, **_):
    if not enabled():
        return json.dumps({"ok": False, "error": "tool_disabled"})
    try:
        data = access.arguments(arguments)
    except (ValueError, TypeError):
        return json.dumps({"ok": False, "error": "invalid_arguments"})
    try:
        profile, turn = current_turn()
        result = access.request_host(data, profile, turn, socket_path=os.environ["QINTOPIA_RESIDENT_ARRIVAL_SOCKET"],
                                     server_uid=int(os.environ["QINTOPIA_RESIDENT_ARRIVAL_SERVER_UID"]),
                                     credential_file=os.environ["QINTOPIA_RESIDENT_ARRIVAL_CREDENTIAL_FILE"])
    except (ImportError, KeyError, AttributeError, PermissionError):
        result = {"ok": False, "error": "trusted_context_required"}
    except (ValueError, TypeError, OSError):
        result = {"ok": False, "error": "host_result_unconfirmed"}
    return json.dumps(result, ensure_ascii=False)


_copy_spec = importlib.util.spec_from_file_location("_arrival_copywriting", Path(__file__).with_name("copywriting.py"))
copywriting = importlib.util.module_from_spec(_copy_spec)
_copy_spec.loader.exec_module(copywriting)


def register(ctx):
    copywriting.register(ctx, current_turn)
    if not enabled():
        return
    description = "按已登记的排房事项发送入住预告或补发对应原卡。无卡先发文字；不制卡、不改卡、不额外发原照片。"
    ctx.register_tool(name=access.TOOL, toolset="qintopia_resident_arrival", handler=handle, check_fn=enabled,
                      description=description, schema={"name": access.TOOL, "description": description, "parameters": {
                          "type": "object", "additionalProperties": False, "required": ["case_ref"],
                          "properties": {"case_ref": {"type": "string", "format": "uuid", "description": "已登记的本次住宿事项引用"}},
                      }})


class ArrivalGateway:
    """Private outlet on Erhua's connected QiWe loop. No model or webhook credentials cross it."""

    def __init__(self, adapter, config_path):
        self.adapter = adapter
        self.config_path = config_path
        config = access.unique_json(access.private_file(config_path))
        self.path = Path(config["socket"])
        self.uid = config["service_uid"]
        self.guid = config["guid"]
        self.routes = access.qiwe_targets(config)
        self.hosts = config["media_hosts"]
        self.active = False
        self.connections = {}
        if (not self.path.is_absolute() or self.path.resolve() != self.path
                or type(self.uid) is not int or self.uid <= 0 or self.uid == os.geteuid()
                or not isinstance(self.hosts, list) or not self.hosts
                or any(not isinstance(h, str) or not h or h != h.lower() for h in self.hosts)):
            raise ValueError("invalid_arrival_outlet")
        parent = self.path.parent.stat()
        if parent.st_uid != os.geteuid() or parent.st_mode & 0o027:
            raise PermissionError("unsafe_gateway_directory")

    @classmethod
    async def connect(cls, adapter, config_path):
        import asyncio
        import socket
        gateway = cls(adapter, config_path)
        gateway.check()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            gateway.identity = access.bind_listener(listener, gateway.path, 100)
            gateway.server = await asyncio.start_unix_server(gateway.receive, sock=listener.dup(), limit=2048)
        gateway.active = True
        return gateway

    async def stop(self):
        if not self.active:
            return
        self.active = False
        import asyncio
        self.server.close()
        # A peer can be silent at any handshake step. Closing a stream
        # after commit cannot prove non-delivery, so never send a refusal here.
        clients = self.connections.copy()
        for task, writer in clients.items():
            writer.close()
            task.cancel()
        try:
            async with asyncio.timeout(1):
                await self.server.wait_closed()
                if clients:
                    await asyncio.wait(clients)
        finally:
            access.remove_listener(self.path, self.identity)

    def check(self):
        config = access.unique_json(access.private_file(self.config_path))
        q = self.adapter.qiwe
        if (config["enabled"] is not True or config["socket"] != str(self.path)
                or Path(os.getenv("HERMES_HOME", "")) != Path.home() / ".hermes/profiles/erhua"
                or config["service_uid"] != self.uid or config["guid"] != self.guid or q.guid != self.guid
                or not self.guid or not q.send_enabled or not q.webhook_auth_required or not q.webhook_auth_token
                or config["media_hosts"] != self.hosts):
            raise PermissionError("arrival_outlet_disabled")
        return access.qiwe_targets(config)

    async def receive(self, reader, writer):
        import asyncio
        task = asyncio.current_task()
        self.connections[task] = writer
        try:
            if not self.active or access.peer_uid(writer.get_extra_info("socket")) != self.uid:
                return
            async with asyncio.timeout(access.OUTLET_FRAME_SECONDS) as deadline:
                await self.dispatch(reader, writer, deadline)
        except Exception:
            # No positive reply is possible on an unconfirmed send. The host
            # owns durable recovery and cannot switch to a fallback channel.
            return
        finally:
            self.connections.pop(task, None)
            writer.close()

    async def dispatch(self, reader, writer, deadline):
        import asyncio
        from hashlib import sha256
        from uuid import UUID

        header = access.unique_json(await reader.readline())
        if not isinstance(header, dict):
            raise ValueError("invalid_arrival_header")
        target, chat = header["target"], header["chat"]

        def check_route():
            binding = (header["namespace"], chat)
            if not self.active or self.routes.get(target) != binding or self.check().get(target) != binding:
                raise PermissionError("arrival_target_denied")

        check_route()
        if set(header) == {"target", "namespace", "chat", "draft"}:
            text = await copywriting.draft(self.adapter._arrival_llm, header["draft"])
            check_route()
            writer.write(json.dumps({"target": target, "draft": text}, ensure_ascii=False).encode() + b"\n")
            await writer.drain()
            return
        if set(header) == {"target", "namespace", "chat", "check_text_size"}:
            size = header["check_text_size"]
            if type(size) is not int or not 0 < size <= 32768:
                raise ValueError("invalid_arrival_part")
            data = await reader.readexactly(size)
            check_route()
            self.adapter.arrival_text_body(chat, data)
            writer.write(json.dumps({"target": target, "checked_text": sha256(data).hexdigest()}).encode() + b"\n")
            await writer.drain()
            return
        if set(header) == {"target", "namespace", "chat", "member_hash"}:
            member_hash = header["member_hash"]
            if not isinstance(member_hash, str) or not access.TOKEN.fullmatch(member_hash):
                raise ValueError("invalid_member")
            from datetime import datetime, timezone
            observed = datetime.now(timezone.utc).isoformat()
            if not await self.adapter.arrival_member_present(chat, member_hash):
                raise PermissionError("current_target_membership_required")
            check_route()
            writer.write(json.dumps({"target": target, "member_hash": member_hash, "observed": observed}).encode() + b"\n")
            await writer.drain()
            return
        fields = {"target", "namespace", "chat", "part", "size", "attempt", "digest"}
        if header.get("part") == "image":
            fields.update(("media_checks", "paired_size", "paired_digest"))
            if header.get("media_checks") is not True:
                raise PermissionError("media_checks_required")
        if set(header) != fields:
            raise ValueError("invalid_arrival_header")
        attempt = header["attempt"]
        part, size = header["part"], header["size"]
        if (part not in ("text", "image") or type(size) is not int or str(UUID(attempt)) != attempt
                or not 0 < size <= (32768 if part == "text" else 10 * 1024 * 1024)):
            raise ValueError("invalid_arrival_part")

        data = await reader.readexactly(size)
        if sha256(data).hexdigest() != header["digest"] or (part == "image" and not data.startswith(b"\x89PNG\r\n\x1a\n")):
            raise ValueError("arrival_content_mismatch")

        pending_text = b""
        if part == "image":
            count = header["paired_size"]
            if type(count) is not int or not 0 <= count <= 32768:
                raise ValueError("invalid_arrival_part")
            pending_text = await reader.readexactly(count)
            if sha256(pending_text).hexdigest() != header["paired_digest"]:
                raise ValueError("arrival_content_mismatch")

        # One authorization can include several timed ledger, membership
        # and Feishu calls. Share the remaining window across the steps
        # without cutting any one of them off at a fraction of that limit.
        remaining = access.HOST_SECONDS - access.OUTLET_FRAME_SECONDS
        deadline.reschedule(asyncio.get_running_loop().time() + remaining)

        refused = {"not_sent": attempt, "digest": header["digest"]}

        async def authorize(step="commit"):
            check_route()
            request = {"ready": attempt, "digest": header["digest"]}
            if part == "image":
                request["paired_digest"] = header["paired_digest"]
            if step != "commit":
                request["media"] = step
            writer.write(json.dumps(request).encode() + b"\n")
            await writer.drain()
            if access.unique_json(await reader.readline()) != {step: attempt}:
                raise PermissionError("arrival_not_committed")
            # Only a matching commit followed by a failed local check can
            # prove non-submission. No transport or receipt errors reach here.
            try:
                check_route()
                if pending_text:
                    self.adapter.arrival_text_body(chat, pending_text)
            except (OSError, KeyError, ValueError, TypeError):
                if step == "commit":
                    writer.write(json.dumps(refused).encode() + b"\n")
                    await writer.drain()
                raise

        # The adapter awaits the final check immediately before group submission.
        receipt = await self.adapter.send_resident_arrival(chat, part, data, attempt, self.hosts, check_route, authorize)
        if part == "text" and receipt is getattr(self.adapter, "ARRIVAL_TEXT_NOT_SUBMITTED", object()):
            result = refused
        else:
            result = {"attempt": attempt, "receipt": access.confirmed_receipt(receipt)}
        writer.write(json.dumps(result).encode() + b"\n")
        await writer.drain()
