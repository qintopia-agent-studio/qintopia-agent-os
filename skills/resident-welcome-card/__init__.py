"""Hermes standalone welcome-card tool. The caller cannot set the acting identity."""

import importlib.util
import json
import logging
import os
import re
import time
import uuid
from collections import OrderedDict
from contextvars import copy_context
from pathlib import Path
from threading import Lock

# Hermes may load standalone plugins under a generated module name.
_spec = importlib.util.spec_from_file_location("qintopia_welcome_card_access", Path(__file__).with_name("profile_access.py"))
access = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(access)
TOOL = access.TOOL
_inbound = OrderedDict()
_inbound_lock = Lock()


def observe_wecom(event, **_):
    """Capture a single human text from the native transport, before model dispatch."""
    source = event.source
    if (getattr(source.platform, "value", source.platform) != "wecom" or event.internal
            or source.is_bot or not event.allow_gateway_control or getattr(event, "_hermes_startup_restore_replay", False)):
        return
    raw = event.raw_message
    body = raw.get("body") if isinstance(raw, dict) else None
    if not isinstance(body, dict) or body.get("msgtype") != "text":
        return
    sender = body.get("from")
    content = body.get("text")
    if not isinstance(sender, dict) or not isinstance(content, dict):
        return
    sender = sender.get("userid")
    chat = body.get("chatid") or sender
    kind = "group" if body.get("chattype") == "group" else "direct"
    headers = raw.get("headers")
    mid = body.get("msgid") or (headers.get("req_id") if isinstance(headers, dict) else None)
    text = content.get("content")
    if kind == "group" and isinstance(text, str):
        text = re.sub(r"^@\S+\s*", "", text).strip()
    observed = int(event.timestamp.timestamp())
    if (not all(isinstance(x, str) and x for x in (sender, chat, mid, text)) or sender != source.user_id
            or chat != source.chat_id or mid != event.message_id or kind != ("direct" if source.chat_type == "dm" else source.chat_type)
            or text.strip() != event.text.strip() or not 0 < len(text) <= 1000
            or ("卡" not in text and "照片" not in text)):
        return
    key = (source.profile or None, kind, chat, sender, mid)
    with _inbound_lock:
        previous = _inbound.get(key)
        if previous and previous["text"] == text.strip():
            return
        _inbound[key] = {"text": text.strip(), "observed": observed, "id": str(uuid.uuid4())}
        _inbound.move_to_end(key)
        if len(_inbound) > 128:
            _inbound.popitem(last=False)


def enabled():
    return os.environ.get("QINTOPIA_WELCOME_CARD_TOOL_ENABLE") == "1"


def current_turn():
    from gateway import session_context

    bound = copy_context()
    variables = session_context._VAR_MAP

    def current(name):
        variable = variables.get("HERMES_SESSION_" + name)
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
    chat_type = current("CONVERSATION_TYPE") if platform == "qiwe" and (
        variables.get("HERMES_SESSION_CONVERSATION_TYPE") in bound) else current("CHAT_TYPE")
    if chat_type in ("room", "group_chat"):
        chat_type = "group"
    turn = access.validate_turn({
        "platform": platform, "chat_type": "direct" if chat_type == "dm" else chat_type,
        "chat_id": current("CHAT_ID"), "sender_id": current("USER_ID"), "message_id": current("MESSAGE_ID"),
    })
    if turn["platform"] == "workflow":
        raise PermissionError("trusted_context_required")
    if platform == "wecom":
        with _inbound_lock:
            origin = tuple(turn[k] for k in ("chat_type", "chat_id", "sender_id", "message_id"))
            observed = _inbound.get((profile, *origin)) or _inbound.get((None, *origin))
            if observed and 0 <= time.time() - observed["observed"] < 1800:
                turn["native_message"] = dict(observed)
    return profile, turn


def handle(arguments, **_):
    if not enabled():
        return json.dumps({"ok": False, "error": "tool_disabled"})
    try:
        command = access.arguments(arguments)
        if os.environ.get("QINTOPIA_WELCOME_CARD_DELIVERY") == "card_only" and command["mode"] != "card_only":
            return json.dumps({"ok": False, "error": "not_authorized"})
    except ValueError:
        return json.dumps({"ok": False, "error": "invalid_arguments"})
    try:
        profile, turn = current_turn()
    except (ImportError, AttributeError, KeyError, ValueError, PermissionError):
        return json.dumps({"ok": False, "error": "trusted_context_required"})
    try:
        value = access.request_host(
            arguments, profile, turn, socket_path=os.environ["QINTOPIA_WELCOME_CARD_SOCKET"],
            server_uid=int(os.environ["QINTOPIA_WELCOME_CARD_SERVER_UID"]),
            credential_file=os.environ["QINTOPIA_WELCOME_CARD_CREDENTIAL_FILE"],
        )
    except (OSError, KeyError, TypeError, ValueError):
        value = {"ok": False, "error": "host_result_unconfirmed"}
    return json.dumps(value, ensure_ascii=False)


def register(ctx):
    binding = os.environ.get("QINTOPIA_WELCOME_GATEWAY_CONFIG")
    if binding:
        gateway = GatewayDelivery(access.unique_json(access.private_file(binding)))
        ctx.register_platform_handler("wecom", gateway.attach)
    if not enabled():
        return
    if hasattr(ctx, "register_hook"):
        ctx.register_hook("pre_gateway_dispatch", observe_wecom)
    card_only = os.environ.get("QINTOPIA_WELCOME_CARD_DELIVERY") == "card_only"
    description = "从受权的入住申请制作欢迎卡并保存到申请附件。"
    fields = {"application_ref": {"type": "string", "description": "固定入住申请表中的记录 ID"}}
    if not card_only:
        description += "默认只制卡。只制作或不发群时仅归档。要求按条件发送时填写获准业务目标。"
        fields["application_ref"]["description"] += "。四老师当次企微明确制卡、索卡或索照片时也可用 name:完整花名 或 name:完整姓名。"
        fields.update(mode={"type": "string", "enum": ["card_only", "send_if_allowed"], "default": "card_only"},
                      target={"type": "string", "description": "发送时使用已登记的业务目标"})
    ctx.register_tool(
        name=TOOL, toolset="qintopia_welcome_card", handler=handle, check_fn=enabled,
        description=description, emoji="🖼️",
        schema={"name": TOOL, "description": description, "parameters": {
            "type": "object", "additionalProperties": False, "required": ["application_ref"],
            "properties": fields,
        }},
    )


class GatewayDelivery:
    """Single destination, existing WeCom subscription, one attempt per connection."""

    def __init__(self, config):
        self.path = Path(config["socket"])
        self.uid = config["service_uid"]
        self.chat = config["conversation_ref"]
        self.server = None
        self.adapter = None
        if (not self.path.is_absolute() or not access.identifier(self.chat)
                or type(self.uid) is not int or self.uid == os.geteuid()):
            raise ValueError("invalid_gateway_binding")

    def attach(self, native, adapter):
        import asyncio
        if self.server is None or self.server.done():
            parent = self.path.parent.stat()
            if parent.st_uid != os.geteuid() or parent.st_mode & 0o027:
                raise PermissionError("unsafe_gateway_directory")
            self.server = asyncio.create_task(self.listen())
            self.server.add_done_callback(self.listener_stopped)
        self.adapter = adapter

    @staticmethod
    def listener_stopped(task):
        if not task.cancelled() and task.exception():
            logging.error("四老师欢迎卡投递入口启动失败，请检查本地连接配置。")

    async def listen(self):
        import asyncio
        import socket
        # Bind explicitly. asyncio's path= can unlink another live listener.
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(str(self.path))
            os.chmod(self.path, 0o660)
            identity = self.path.lstat()
            try:
                # StreamReader's line limit excludes the delimiter. The body uses readexactly.
                async with await asyncio.start_unix_server(
                        self.receive, sock=listener, limit=access.GATEWAY_HEADER_LIMIT - 1) as server:
                    await server.serve_forever()
            finally:
                if self.path.exists() and os.path.samestat(identity, self.path.lstat()):
                    self.path.unlink()

    async def receive(self, reader, writer):
        import asyncio
        try:
            if access.peer_uid(writer.get_extra_info("socket")) != self.uid:
                return
            receipt = await asyncio.wait_for(self.dispatch(reader), 90)
            writer.write(json.dumps({"receipt": receipt}).encode() + b"\n")
            await writer.drain()
        except Exception:
            logging.warning("四老师企微投递未确认，请核对连接、订阅及群回执。")
            return
        finally:
            writer.close()

    async def dispatch(self, reader):
        raw = await reader.readline()
        if len(raw) > access.GATEWAY_HEADER_LIMIT or not raw.endswith(b"\n"):
            raise ValueError("invalid_delivery")
        header = access.unique_json(raw)
        if not isinstance(header, dict) or set(header) != {"target", "chat", "part", "size"}:
            raise ValueError("invalid_delivery")
        size = header["size"]
        part = header["part"]
        if (header["chat"] != self.chat or type(size) is not int or not access.gateway_part_allowed(header["target"], part)
                or not 0 < size <= (32768 if part == "text" else 10 * 1024 * 1024)):
            raise ValueError("invalid_delivery")
        data = await reader.readexactly(size)
        adapter = self.adapter
        if not adapter or not adapter.is_connected:
            raise ValueError("gateway_unavailable")
        if part == "text":
            # A cached passive reply id may belong to a different operator turn.
            reply = await adapter._send_proactive_markdown(self.chat, data.decode())
        else:
            media = await adapter._upload_media_bytes(data, "image", "welcome.png" if part == "image" else "photo.jpg")
            reply = await adapter._send_media_message(self.chat, "image", media["media_id"])
        if reply.get("errcode") == 846609:
            logging.error("四老师企微订阅失效，请检查重复连接。")
        if reply.get("errcode") != 0 or not access.identifier(adapter._payload_req_id(reply)):
            raise ValueError("unconfirmed")
        return adapter._payload_req_id(reply)
