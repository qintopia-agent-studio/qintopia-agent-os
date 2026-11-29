"""Hermes standalone welcome-card tool. The caller cannot set the acting identity."""

import importlib.util
import json
import os
from contextvars import copy_context
from pathlib import Path

# Hermes may load standalone plugins under a generated module name.
_spec = importlib.util.spec_from_file_location("qintopia_welcome_card_access", Path(__file__).with_name("profile_access.py"))
access = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(access)
TOOL = access.TOOL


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
