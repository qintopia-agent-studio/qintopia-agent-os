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
        return call(tool, arguments, ok=ok)

    def call(tool, arguments, *, ok=True):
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

    def registration(step):
        print(step, flush=True)
        assert input() == "ready"

    def acknowledge(text, message):
        body = gateway._build_send_body(owner, text, guid=gateway.qiwe.guid, is_group=False)
        result = adapter.SendResult(success=True, raw_response={
            "code": 0, "data": {"isSendSuccess": 1, "msgServerId": message}})
        asyncio.run(adapter._record_management_preview(gateway.qiwe, body, result))

    def propose(args, message):
        proposal = turn(owner, "调整同事权限", prepare, args)
        acknowledge(proposal["display"], message)
        return proposal

    def approve(proposal, message, ok=True):
        return turn(owner, "这份范围合适，照此办理", prepare,
                    {**confirm, "receipt": proposal["receipt"]}, quote=message, ok=ok)

    def rights():
        return turn(peer, "现在我有什么权限", query, {"view": "groups"})["groups"][0]["permissions"]

    news = {**grant, "capability": "daily_news", "permissions": ["view", "preview"]}
    demo = {**grant, "capability": "demo_activity", "permissions": ["view", "close_registration"]}
    available = turn(owner, "可委派的业务", query, {"view": "groups"})["delegations"]
    assert "daily_news" not in available and available["demo_activity"]["actions"]["close_registration"] == "关闭报名"
    turn(owner, "尚未启用", prepare, news, ok=False)
    turn(owner, "未知业务", prepare, {**grant, "capability": "unregistered"}, ok=False)
    first = propose(demo, "980")
    assert "活动管理" in first["display"] and "关闭报名" in first["display"]
    acknowledge("另外一个问题", "981")
    time.sleep(1.05)  # Neither timing nor a single open proposal proves the target.
    approve(first, None, ok=False)
    # Recover on the same authenticated inbound message without another user turn.
    original = {"view": "receipt", "receipt": first["receipt"]}
    assert call(query, original)["status"] == "not_confirmed"
    second = call(prepare, demo)
    assert second["receipt"] != first["receipt"]
    acknowledge(second["display"], "982")
    acknowledge("另一个私聊问题", "983")
    assert "demo_activity" not in rights()
    active = approve(second, "982")
    assert active["receipt"] == second["receipt"]
    assert call(query, original)["status"] == "not_confirmed"
    assert rights()["demo_activity"] == demo["permissions"]
    revoke_demo = {"action": "revoke", "grant": active["grant"]["id"]}
    assert approve(propose(revoke_demo, "984"), "984")["status"] == "revoked"
    assert "demo_activity" not in rights()

    registration("enable_news")
    for source, target in ((demo, news), (news, demo)):
        turn(owner, "跨业务动作", prepare, {**source, "permissions": target["permissions"]}, ok=False)
    demo_proposal = propose(demo, "985")
    news_proposal = propose(news, "986")
    approve(news_proposal, "985", ok=False)
    approve(demo_proposal, "986", ok=False)
    assert "daily_news" not in rights() and "demo_activity" not in rights()
    pending = propose(news, "987")
    registration("disable_news")
    approve(pending, "987", ok=False)
    assert "daily_news" not in rights()
    registration("enable_news")
    assert "daily_news" not in rights()
    stale = propose(news, "990")
    registration("disable_news")
    registration("enable_news")
    approve(stale, "990", ok=False)
    assert "daily_news" not in rights()
    active = approve(propose(demo, "988"), "988")
    assert approve(propose(news, "989"), "989")["status"] == "granted"
    both = rights()
    assert both["daily_news"] == news["permissions"] and both["demo_activity"] == demo["permissions"]
    registration("remove_demo")
    remaining = rights()
    assert "demo_activity" not in remaining and remaining["daily_news"] == news["permissions"]
    turn(owner, "已移除的业务", prepare, demo, ok=False)
    turn(owner, "旧回执不能重新确认", prepare, {**confirm, "receipt": active["receipt"]}, quote="989", ok=False)


if __name__ == "__main__":
    main()
