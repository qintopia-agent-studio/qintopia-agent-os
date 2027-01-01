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
