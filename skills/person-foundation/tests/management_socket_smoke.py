"""Paired with the ignored management broker test. The peer simulates NATS and Hermes only."""
import asyncio
import json
import os
import sys
import time
import types
from uuid import uuid4

from test_trusted_tools import Context, ROOT, load


def main():
    if (os.environ.get("QINTOPIA_FOUNDATION_LOCAL_ENABLE") != "1"
            or os.environ.get("QINTOPIA_FOUNDATION_GATEWAY_ID") != "synthetic-qiwe-one"):
        raise RuntimeError("isolated_fixture_required")
    sys.path.insert(0, str(ROOT / "skills/qiwe"))
    import adapter
    from nats_capture import build_capture_events

    session = {"QINTOPIA_PROFILE_ID": os.environ["QINTOPIA_PROFILE_ID"]}
    sys.modules["gateway.session_context"] = types.SimpleNamespace(get_session_env=session.get)
    plugin = load("skills/qintopia-tools/variants/erhua/__init__.py", "erhua_socket_fixture")

    def mount():
        ctx = Context()
        plugin.register(ctx)
        return ctx.tools

    tools = mount()
    gateway = adapter.QiWeAdapter.__new__(adapter.QiWeAdapter)
    gateway.qiwe = adapter.QiWeConfig(guid="sim-device", bot_user_id="sim-receiver", send_enabled=True)
    query, prepare = ("qintopia_person_management_" + key for key in ("query", "prepare"))

    def turn(sender, text, tool, arguments, *, ok=True, quote=None):
        item = {"cmd": 15000, "timestamp": int(time.time()), "msgType": 2, "guid": "sim-device",
                "senderId": sender, "userId": "sim-receiver", "msgUniqueIdentifier": str(uuid4()),
                "fromRoomId": 0, "msgData": {"content": text}}
        if quote:
            item["msgData"]["reply"] = {"msgServerId": quote}
        parsed = adapter.parse_qiwe_payload({"data": [item]}, direct_allow_all=True, bot_user_id="sim-receiver")
        assert adapter._private_source_valid(parsed, adapter.QiWeConfig(guid=item["guid"], bot_user_id=item["userId"]))
        raw, message, event = build_capture_events(parsed, json.dumps(parsed.payload).encode())
        raw.update(gateway._issue_management_turn(parsed, ingress_auth_verified=True))
        print(json.dumps([raw, message]), flush=True)
        assert input() == "stored"
        session.update(HERMES_SESSION_PLATFORM="qiwe", HERMES_SESSION_CHAT_ID=parsed.chat_id,
                       HERMES_SESSION_USER_ID=parsed.sender_id, HERMES_SESSION_MESSAGE_ID=event,
                       HERMES_SESSION_CONVERSATION_TYPE=parsed.conversation_type)
        response = json.loads(tools[tool]["handler"](arguments))
        if response["ok"] != ok:
            raise AssertionError(response.get("error", {}).get("code", "unexpected_success"))
        return response.get("result")

    owner, peer = "sim-owner", "sim-peer"
    assert turn(owner, "二花，我是你的管理员么", query, {"view": "self"})["role"] == "owner"
    applications = turn(owner, "有哪些申请", query, {"view": "applications"})["applications"]
    grant = {"action": "grant", "application": applications[0]["application"], "group": "AI 群",
             "capability": "group_operations", "permissions": ["view"]}
    preview = turn(owner, "只允许他看这个群", prepare, grant)
    confirm = {"action": "check_reply"}
    turn(owner, "先别改", prepare, confirm, ok=False)
    os.environ["QINTOPIA_ERHUA_MANAGEMENT_PAUSED"] = "1"
    turn(owner, preview["reply"], prepare, confirm, ok=False)
    assert turn(owner, "办理了吗", query, {"view": "receipt", "receipt": preview["receipt"]})["status"] == "not_confirmed"
    del os.environ["QINTOPIA_ERHUA_MANAGEMENT_PAUSED"]
    preview = turn(owner, "重新预览该权限", prepare, grant)
    saved = turn(owner, preview["reply"], prepare, confirm)
    assert saved["status"] == "granted"
    assert turn(owner, "刚才办好了吗", query, {"view": "receipt", "receipt": preview["receipt"]})["grant"] == saved["grant"]

    old = tools[prepare]
    os.environ["QINTOPIA_ERHUA_MANAGEMENT_TOOLS"] = "management_query"
    tools = mount()
    assert prepare not in tools and "qintopia_person_context" in tools
    groups = turn(peer, "我能管哪些群", query, {"view": "groups"})["groups"]
    assert [group["name"] for group in groups] == ["AI 群"]
    os.environ["QINTOPIA_ERHUA_MANAGEMENT_TOOLS"] += ",management_prepare"
    tools = mount()
    assert not json.loads(old["handler"](confirm))["ok"]
    revoke = turn(owner, "撤销刚才的授权", prepare, {"action": "revoke", "grant": saved["grant"]["id"]})
    assert turn(owner, revoke["reply"], prepare, confirm)["status"] == "revoked"
    assert turn(peer, "我现在能管什么", query, {"view": "groups"})["groups"] == []
    turn(owner, preview["reply"], prepare, confirm, ok=False)
    os.environ["QINTOPIA_ERHUA_MANAGEMENT_TOOLS"] = "management_query"
    tools = mount()
    assert prepare not in tools
    os.environ["QINTOPIA_ERHUA_MANAGEMENT_TOOLS"] += ",management_prepare"
    tools = mount()
    assert turn(peer, "我现在能管什么", query, {"view": "groups"})["groups"] == []
    assert len(turn(owner, "我能管什么", query, {"view": "groups"})["groups"]) == 2
    fresh = turn(owner, "另外给他一天查看权限", prepare, {**grant, "duration_days": 1})
    assert turn(owner, fresh["reply"], prepare, confirm)["grant"]["expires"]

    news = turn(owner, "也让他试一期简报", prepare, {**grant, "capability": "daily_news",
                                                "permissions": ["view", "preview"]})
    body = gateway._build_send_body(owner, news["display"], sender_id="", sender_display_names=[],
                                    guid=gateway.qiwe.guid, is_group=False, reply_ref=None)
    result = adapter.SendResult(success=True, raw_response={"code": 0, "data": {"isSendSuccess": 1, "msgServerId": "987"}})
    asyncio.run(adapter._record_management_preview(gateway.qiwe, body, result))
    # The first legacy proposal is still open. Bind to the exact accepted preview.
    saved = turn(owner, "这份范围合适，照此办理", prepare, {**confirm, "receipt": news["receipt"]}, quote="987")
    assert saved["status"] == "granted"
    groups = turn(peer, "现在我有什么权限", query, {"view": "groups"})["groups"]
    assert groups[0]["permissions"]["daily_news"] == ["view", "preview"]


if __name__ == "__main__":
    main()
