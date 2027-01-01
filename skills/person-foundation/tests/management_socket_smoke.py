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
    query, prepare = ("qintopia_person_management_" + key for key in ("query", "prepare"))

    def turn(sender, text, tool, arguments, *, ok=True, reply=None, sent_at=None):
        item = {"cmd": 15000, "timestamp": int(time.time()) if sent_at is None else sent_at, "msgType": 2, "guid": "sim-device",
                "senderId": sender, "userId": "sim-receiver", "msgUniqueIdentifier": str(uuid4()),
                "fromRoomId": 0, "msgData": {"content": text}}
        if reply is not None:
            item["msgData"]["reply"] = reply
        parsed = adapter.parse_qiwe_payload({"data": [item]}, direct_allow_all=True, bot_user_id="sim-receiver")
        assert adapter._private_source_valid(parsed, adapter.QiWeConfig(guid=item["guid"], bot_user_id=item["userId"]))
        raw, message, event = build_capture_events(parsed, json.dumps(parsed.payload).encode())
        print(json.dumps([raw, message]), flush=True)
        assert input() == "stored"
        session.update(HERMES_SESSION_PLATFORM="qiwe", HERMES_SESSION_CHAT_ID=parsed.chat_id,
                       HERMES_SESSION_USER_ID=parsed.sender_id, HERMES_SESSION_MESSAGE_ID=event,
                       HERMES_SESSION_CONVERSATION_TYPE=parsed.conversation_type)
        response = json.loads(tools[tool]["handler"](arguments))
        if response["ok"] != ok:
            raise AssertionError(response.get("error", {}).get("code", "unexpected_success"))
        return response.get("result") if ok else response["error"]

    owner, peer = "sim-owner", "sim-peer"
    assert turn(owner, "二花，我是你的管理员么", query, {"view": "self"})["role"] == "owner"
    if os.environ.get("QINTOPIA_ERHUA_DAILY_NEWS_MANAGEMENT") == "1":
        # Exercise the actual private adapter path with a simulated HTTP boundary.
        # No configured endpoint, token, external transport or contact lookup.
        os.environ["HERMES_HOME"] = os.path.join(os.environ["HOME"], ".hermes/profiles/erhua")
        sender = object.__new__(adapter.QiWeAdapter)
        sender.qiwe = adapter.QiWeConfig(
            guid="sim-device", bot_user_id="sim-receiver", send_enabled=True, contact_guard_enabled=False,
        )

        def deliver(proposal, *, chat=owner, raw=None, ok=True, suffix="", guid="sim-device"):
            text = proposal["reply"] + suffix
            posted = []
            response = raw if raw is not None else {
                "code": 0, "data": {"msgUniqueIdentifier": str(uuid4()), "isSendSuccess": 1,
                                     "toId": chat, "guid": guid},
            }

            async def fake_post(body):
                posted.append(body)
                return adapter.SendResult(success=ok, raw_response=response)

            sender._post_qiwe_body = fake_post
            result = asyncio.run(sender.send(chat, text, metadata={"chat_type": "direct", "guid": guid}))
            assert len(posted) == 1 and result.success is ok
            assert posted[0]["method"] == "/msg/sendText" and posted[0]["params"]["content"] == text
            assert posted[0]["params"]["toId"] == chat
            data = response.get("data") or {}
            return {"msgId": data.get("msgUniqueIdentifier") or data.get("msgServerId"),
                    "content": text, "userId": "sim-receiver", "msgType": 0}

        def unquoted_decision(text, *, ok=True):
            # Produce a genuine later timestamp on the same test database clock.
            print("next-qiwe-second", flush=True)
            return turn(owner, text, prepare, confirm, ok=ok, sent_at=int(input()))

        # An in-scope owner has news management without a per-capability grant.
        assert turn(owner, "我给谁授权了？", query, {"view": "grants"})["grants"] == []
        groups = turn(owner, "我可以管理哪些群？", query, {"view": "groups"})["groups"]
        assert {group["name"] for group in groups} >= {"在地群", "AI 群"}
        for group in groups:
            assert set(group["permissions"]["daily_news"]) == {
                "view", "create", "change_time", "edit_content", "pause", "resume", "preview", "result",
                "approve_publish", "revoke_publish"
            }
        listing = {"view": "news", "group": "在地群"}
        assert turn(owner, "在地群的新闻是怎么安排的", query, listing)["plans"] == []
        turn(peer, "也让我看一下", query, listing, ok=False)
        create = {"action": "news", "group": "在地群", "operation": "create",
                  "patch": {"time": "07:30", "settings": {"preference": "科技和生活", "exclude": ["娱乐"]}}}
        assert turn(owner, "直接建计划。", prepare, create, ok=False)["code"] == "news_publish_not_authorized"
        initial = turn(owner, "这个群开通新闻了吗？", query, listing)
        assert not initial["publication_allowed"] and initial["can_approve_publish"]
        approve = {"action": "news", "group": "在地群", "operation": "approve_publish"}
        confirm = {"action": "check_reply"}
        proposal = turn(owner, "允许在在地群发布每日新闻。", prepare, approve)
        assert proposal["preview"]["impact"]["active_plans"] == 0
        assert proposal["preview"]["after"]["publication_allowed"]
        assert "确认管理" not in proposal["reply"] and "在地群" in proposal["reply"]
        deliver(proposal, ok=False)
        deliver(proposal, raw={"dryRun": True})
        deliver(proposal, raw={"code": 0, "data": {}})
        deliver(proposal, raw={"data": {"msgUniqueIdentifier": "no-code"}})
        deliver(proposal, raw={"code": False, "data": {"msgUniqueIdentifier": "wrong-type"}})
        for bad in ({"isSendSuccess": 0}, {"isSendSuccess": True}, {"isSendSuccess": "1"},
                    {"toId": peer}, {"guid": "other-device"}, {"msgUniqueIdentifier": -1},
                    {"msgServerId": False}, {"msgServerId": "bad id"}):
            deliver(proposal, raw={"code": 0, "data": {"msgUniqueIdentifier": str(uuid4()), **bad}})
        deliver(proposal, chat=peer)
        deliver(proposal, guid="other-device")
        deliver(proposal, suffix="改写过的内容")
        assert turn(owner, "好的", prepare, confirm, ok=False)["code"] == "news_preview_delivery_required"
        assert not turn(owner, "许可改变了吗？", query, listing)["publication_allowed"]
        # An older private question may complete after the news preview.
        # No bare, misdirected, ambiguous or altered response can approve it.
        ai_approval = {**approve, "group": "AI 群"}
        previous = None
        for mode in ("direct_wrong", "bare", "other", "stale", "missing", "sender", "altered", "conflict", "ambiguous"):
            draft = turn(owner, "让我看看允许 AI 群发布新闻有什么影响。", prepare, ai_approval)
            current = deliver(draft)
            unrelated = deliver({"reply": "之前问的场地也需要我查一下吗？"})
            quote = {"bare": None, "other": unrelated, "stale": previous,
                     "missing": {"content": current["content"]}, "sender": {**current, "userId": peer},
                     "altered": {**current, "content": "其他话题"},
                     "conflict": {**current, "msgUniqueIdentifier": unrelated["msgId"]},
                     "ambiguous": None, "direct_wrong": unrelated}[mode]
            answer = "同意AI 群发布每日新闻" if mode in ("ambiguous", "direct_wrong") else "好的"
            err = (unquoted_decision(answer, ok=False) if mode == "ambiguous" else
                   turn(owner, answer, prepare, confirm, ok=False, reply=quote))
            assert err["code"] == "news_preview_reference_required", (mode, err["code"])
            previous = current
        # A valid primary cannot mask a conflicting server identifier.
        dual = {"msgUniqueIdentifier": str(uuid4()), "msgServerId": 153612345}
        current = deliver(turn(owner, "先预览 AI 群。", prepare, ai_approval), raw={"code": 0, "data": dual})
        bad_pair = {**current, "msgServerId": 153612346}
        assert turn(owner, "好的", prepare, confirm, ok=False, reply=bad_pair)["code"] == "news_preview_reference_required"
        # Neither position of an already-bound pair can be reused on another preview.
        for reused in ({"msgUniqueIdentifier": dual["msgServerId"]},
                       {"msgUniqueIdentifier": str(uuid4()), "msgServerId": dual["msgUniqueIdentifier"]},
                       {"msgUniqueIdentifier": str(uuid4()), "msgServerId": dual["msgServerId"]}):
            draft = turn(owner, "重新预览 AI 群。", prepare, ai_approval)
            quote = deliver(draft, raw={"code": 0, "data": reused})
            err = turn(owner, "可以", prepare, confirm, ok=False, reply=quote)
            assert err["code"] == "news_preview_delivery_required", err["code"]
        assert not turn(owner, "AI 群是否授权？", query, {**listing, "group": "AI 群"})["publication_allowed"]
        proposal = turn(owner, "我想再确认一下开通在地群新闻的影响。", prepare, approve)
        deliver(proposal)
        assert "同意在地群发布每日新闻" in proposal["reply"]
        approved = unquoted_decision("同意在地群发布每日新闻。")
        assert approved["status"] == "publication_approved" and not approved["external_send_executed"]
        assert turn(owner, "现在能发了吗？", query, listing)["publication_allowed"]
        preview = turn(owner, "每天七点半给在地群发综合新闻，多关注科技和生活，去掉娱乐。", prepare, create)
        assert preview["preview"]["after"]["settings"]["limit"] == 15
        assert "确认管理" not in preview["reply"]
        turn(owner, "先不要，就看看。", prepare, confirm, ok=False)
        assert not turn(owner, "查一下", query, listing)["plans"]
        created = turn(owner, "按刚才的方案重新预览。", prepare, create)
        assert all(v in created["reply"] for v in ("每日新闻计划确认", "在地群", "07:30", "科技和生活", "娱乐", "15 条"))
        quote = deliver(created, raw={"code": 0, "data": {"msgUniqueIdentifier": str(uuid4()), "msgServerId": 5234}})
        quote["msgUniqueIdentifier"] = quote.pop("msgId")
        deliver({"reply": "之前问的场地也需要我查一下吗？"})
        saved = turn(owner, "可以。", prepare, confirm, reply=quote)
        assert saved["status"] == "saved" and saved["external_send_executed"] is False
        sample = turn(owner, "我先看个样稿。", query, {**listing, "view": "news_preview"})
        assert sample["preview_only"] and sample["text"].startswith("每日新闻") and "模拟资讯社" in sample["text"]
        plan = saved["plan"]["key"]
        # Model choices are simulated. The actual broker must keep one-off
        # settings out of the saved plan, even when the user refers back to it.
        preference = "小团队可用的技术，融资消息仅限已开放试用的项目"
        trial = turn(owner, "刚才这份先别动。假如只给小团队看，纯融资的除非已经能试用，挑四条看看？",
                     query, {**listing, "view": "news_preview", "plan": plan,
                             "settings": {"preference": preference, "limit": 4}})
        assert trial["preview_only"] and not trial["external_send_executed"]
        assert trial["settings"]["limit"] == 4 and trial["settings"]["preference"] == preference
        assert turn(owner, "原定的还是照旧吧？", query, listing)["plans"] == [saved["plan"]]
        update = {"action": "news", "operation": "update", "group": "在地群", "plan": plan,
                  "with_sample": True, "patch": {"days": [1, 2, 3, 4, 5],
                  "settings": {"limit": 12, "preference": preference,
                               "template": {"title": "在地资讯", "highlights": 3, "sentences": 2}}}}
        proposed = turn(owner, "还是刚才的选题，周末歇着，七点半不动。改成十二条，头三条突出，每条最多两句，"
                               "叫在地资讯。先看效果再定。", prepare, update)
        assert proposed["preview"]["before"] == saved["plan"]
        assert proposed["sample"]["preview_only"] and not proposed["sample"]["external_send_executed"]
        assert proposed["sample"]["text"].startswith("在地资讯") and "模拟资讯社" in proposed["sample"]["text"]
        assert proposed["sample"]["text"] in proposed["reply"] and "周一至周五" in proposed["reply"]
        quote = deliver(proposed, raw={"code": 0, "data": {"msgUniqueIdentifier": str(uuid4()), "msgServerId": 5235}})
        del quote["msgId"]
        quote["msgServerId"] = "5235"
        changed = turn(owner, "嗯，这个可以，以后就这么发。", prepare, confirm, reply=quote)
        assert changed["plan"] == proposed["preview"]["after"] and changed["plan"]["version"] == 2
        assert "sample" not in changed and not changed["external_send_executed"]
        assert changed["plan"]["settings"]["preference"] == preference
        assert changed["plan"]["settings"]["exclude"] == ["娱乐"]
        assert changed["plan"]["schedule"]["time"] == saved["plan"]["schedule"]["time"]
        applications = turn(owner, "已核验的同事有哪些？", query, {"view": "applications"})["applications"]
        assert len(applications) == 1
        grant = {"action": "grant", "application": applications[0]["application"],
                 "group": "在地群", "capability": "daily_news", "permissions": ["view", "preview"]}
        delegation = turn(owner, "让这位同事看在地群的新闻计划和样稿。", prepare, grant)
        assert all(v in delegation["reply"] for v in ("委派确认", "在地群", delegation["preview"]["applicant_name"],
                                                      "查看计划", "预览样稿", "未单设到期日"))
        deliver(delegation, suffix="被改写")
        assert turn(owner, "好的。", prepare, confirm, ok=False)["code"] == "news_preview_delivery_required"
        assert turn(peer, "现在能查了吗？", query, listing, ok=False)["code"] == "management_scope_denied"
        quote = deliver(turn(owner, "请重新预览这份委派。", prepare, grant))
        allowed = turn(owner, "好的。", prepare, confirm, reply=quote)
        assert allowed["status"] == "granted"
        view = turn(peer, "在地群发什么？", query, listing)
        assert view["plans"] == [changed["plan"]] and not view["can_approve_publish"]
        denied = turn(peer, "以后都按我的这份改吧。", prepare, update, ok=False)
        assert denied["code"] == "management_scope_denied"
        assert turn(owner, "这版还在用吗？", query, listing)["plans"] == [changed["plan"]]
        revoke = {**approve, "operation": "revoke_publish"}
        assert turn(peer, "撤销本群新闻发布。", prepare, revoke, ok=False)["code"] == "management_scope_denied"
        assert turn(peer, "我看看样稿。", query, {**listing, "view": "news_preview"})["preview_only"]
        withdrawn = turn(owner, "撤回刚才的新闻授权。", prepare, {"action": "revoke", "grant": allowed["grant"]["id"]})
        assert all(v in withdrawn["reply"] for v in ("撤销", "在地群", "预览样稿", "查看计划"))
        pair = {"msgUniqueIdentifier": str(uuid4()), "msgServerId": 5236}
        quote = deliver(withdrawn, raw={"code": 0, "data": pair})
        quote.update(pair)
        assert turn(owner, "同意。", prepare, confirm, reply=quote)["status"] == "revoked"
        assert turn(peer, "还能看吗？", query, listing, ok=False)["code"] == "management_scope_denied"
        old_query = tools[query]
        del os.environ["QINTOPIA_ERHUA_DAILY_NEWS_MANAGEMENT"]
        tools = mount()
        assert "news" not in str(tools[query]["schema"])
        assert not json.loads(old_query["handler"](listing))["ok"]
        assert turn(owner, "现在我的身份呢", query, {"view": "self"})["role"] == "owner"
        os.environ["QINTOPIA_ERHUA_DAILY_NEWS_MANAGEMENT"] = "1"
        tools = mount()
        assert not json.loads(old_query["handler"](listing))["ok"]
        assert turn(peer, "再给我看看样稿。", query, {**listing, "view": "news_preview"},
                    ok=False)["code"] == "management_scope_denied"
        assert turn(peer, "现在我还能查哪些群？", query, {"view": "groups"})["groups"] == []
        plan = turn(owner, "在地群现在是怎么发的", query, listing)["plans"][0]
        assert plan["schedule"]["days"] == [1, 2, 3, 4, 5]
        assert plan["settings"]["limit"] == 12 and plan["settings"]["template"]["highlights"] == 3
        assert plan["settings"]["template"]["title"] == "在地资讯"
        pause = {"action": "news", "group": "在地群", "plan": plan["key"], "operation": "pause"}
        deliver(turn(owner, "先暂停这期计划。", prepare, pause))
        assert unquoted_decision("确认暂停在地群07:30的每日新闻。")["plan"]["paused"]
        quote = deliver(turn(owner, "恢复原来的新闻计划。", prepare, {**pause, "operation": "resume"}))
        resumed = turn(owner, "确认恢复。", prepare, confirm, reply=quote)["plan"]
        assert not resumed["paused"] and resumed["next_run_at"]
        assert resumed["settings"] == plan["settings"] and resumed["schedule"] == plan["schedule"]
        assert turn(peer, "现在能看吗？", query, listing, ok=False)["code"] == "management_scope_denied"
        preview = turn(owner, "撤销在地群每日新闻发布许可。", prepare, revoke)
        assert preview["preview"]["impact"]["active_plans"] == 1
        assert "撤销" in preview["reply"] and "已启用 1 条" in preview["reply"]
        quote = deliver(preview, raw={"code": 200, "data": {"msgServerId": 1234567}})
        revoked = turn(owner, "确认撤销发布。", prepare, confirm, reply=quote)
        assert revoked["status"] == "publication_revoked" and not revoked["external_send_executed"]
        final = turn(owner, "确认一下还有什么计划？", query, listing)
        assert not final["publication_allowed"] and final["plans"] == [resumed]
        return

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


if __name__ == "__main__":
    main()
