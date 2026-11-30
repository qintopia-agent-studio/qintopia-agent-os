"""Hermes standalone welcome-card tool. The caller cannot set the acting identity."""

import importlib.util
import json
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
            or text.strip() != event.text.strip() or not any(access.manual_request(text, r) for r in ("operations", "requested_media"))):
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
    if not enabled():
        return
    if hasattr(ctx, "register_hook"):
        ctx.register_hook("pre_gateway_dispatch", observe_wecom)
    card_only = os.environ.get("QINTOPIA_WELCOME_CARD_DELIVERY") == "card_only"
    description = "从受权的入住申请制作欢迎卡并保存到申请附件。"
    fields = {"application_ref": {"type": "string", "description": "固定入住申请表中的记录 ID"}}
    if not card_only:
        description += "默认只制卡，要求按条件发送时填写获准业务目标。"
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
