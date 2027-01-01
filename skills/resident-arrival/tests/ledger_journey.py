"""Driven by the Rust PostgreSQL test; only the Feishu/channel boundaries are simulated."""
import asyncio
from contextlib import ExitStack
from contextvars import ContextVar
import hashlib
import importlib.util
import json
import os
import multiprocessing
from pathlib import Path
import socket
import shlex
import subprocess
from pms_fixture import OrderSource
import sys
import tempfile
import threading
import types
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from arrival_access import ArrivalError, request_host
from arrival_host import ArrivalHost, Server
from arrival_service import ArrivalService
from simulated_qiwe import PNG, SimulatedQiWe
sys.path.insert(0, str(ROOT.parent / "resident-welcome-card"))
from adapters import FeishuWelcomeStore, RegisteredWeComSender, load_intake

class DatabaseLedger:
    def __init__(self, socket_path):
        self.path = socket_path

    def step(self, operation=None, **value):
        if operation:
            value["operation"] = operation
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(20)
            sock.connect(self.path)
            sock.sendall(json.dumps(value, ensure_ascii=False, allow_nan=False).encode() + b"\n")
            with sock.makefile("rb") as stream:
                reply = json.loads(stream.readline(65537))
        if not reply["ok"]:
            raise ArrivalError(reply["error"])
        return reply["result"]


class Provider(FeishuWelcomeStore):
    def __init__(self, contexts):
        self.contexts = {item["record"]: item for item in contexts}
        self.resource_sha256 = contexts[0]["resource_sha256"]
        self.card_field = "fldSimulatedCard"
        self.photo_field = "照片"
        self.intake = load_intake()

    def _field_observation(self, record, field):
        return ["模拟原卡列"], self._field_files(record, field)

    def _read_row(self, record, *, include_fields=False):
        fields = {"花名": "模拟" + record, "姓名": "模拟登记名", "自我介绍": "喜欢散步，期待认识朋友。",
                  "手机号码": "13800138000", "允许公开": True}
        fields["模拟原卡列"] = [{"file_token": token, "size": size}
                              for token, size in self._field_files(record, self.card_field)]
        config = {"fields": {"nickname": "花名", "name": "姓名", "phone": "手机号码", "consent": "允许公开"},
                  "consent_value": True}
        if record == "recArrival1":
            fields.update({"兴趣": "阅读。" * 500, "职业": "绘画。" * 500})
            config["fields"].update(interests="兴趣", occupation="职业")
        raw = {"code": 0, "data": {"record": {"record_id": record, "fields": fields}}}
        observed = self.intake.projection(raw, record, config, include_fields=include_fields)
        assert observed["field_hash"] == self.contexts[record]["field_hash"]
        return fields, observed

    def _field_files(self, record, field):
        assert record in self.contexts and field == self.card_field
        if not self.contexts[record].get("available"):
            return []
        older = [("simulated-stale", len(PNG))] if record == "recArrival1" else []
        return older + [("simulated-" + record, len(PNG))]

    def _download(self, record, token, directory):
        assert token == "simulated-" + record
        path = directory / "original.png"
        path.write_bytes(PNG)
        return path

    def render(self, *_):
        raise AssertionError("forwarding must not render")

    def source_photo(self, *_):
        raise AssertionError("forwarding must not publish photos")


class Sender(RegisteredWeComSender):
    def __init__(self, contexts):
        receiver = ROOT / "tests" / "simulated_receiver.py"
        program = {"script": str(receiver), "sha256": hashlib.sha256(receiver.read_bytes()).hexdigest()}
        targets = {item["target"]: {"namespace": item["namespace"], "conversation_ref": item["conversation"],
                   "allowed_profiles": ["erhua"], "text": program, "image": program} for item in contexts}
        self.residents = {item["target"]: "模拟" + item["record"] for item in contexts}
        super().__init__({"python": sys.executable, "targets": targets})
        self.calls = []

    def __call__(self, target, part, content, attempt):
        value = content if part == "text" else content.read_bytes()
        if part == "text":
            assert "13800138000" not in value
            assert value.startswith(self.residents[target] + "预计于") and "已入住" not in value
        else:
            assert value == PNG
        receipt = super().__call__(target, part, content, attempt)
        self.calls.append((target, part, attempt))
        return receipt


def restarted_host(root, path, contexts, calls, ready):
    # Run the real, independently authenticated outlet after remounting. Only
    # OS peer identities, the Feishu/PMS sources and provider HTTP are simulated.
    async def serve():
        targets = {c["target"]: {"namespace": c["namespace"], "conversation_ref": c["conversation"]} for c in contexts}
        by_chat = {c["conversation"]: c for c in contexts}
        with ExitStack() as stack:
            provider = SimulatedQiWe()
            await provider.start(stack, root.resolve(), targets)
            actual = provider.adapter.send_resident_arrival

            async def record(chat, part, raw, attempt, hosts, check_route, authorize):
                c = by_chat[chat]
                if part == "text":
                    assert raw.decode() == f"欢迎 模拟{c['record']} 来到社区，一起从容生活。"
                    assert chat in provider.queries
                else:
                    assert raw == PNG
                provider.receipt = {"isSendSuccess": 1, "msgUniqueIdentifier": "receipt-" + attempt, "toId": chat}
                async def after_callback(step="commit"):
                    nonlocal uploaded_attempt
                    if part == "image" and step == "commit" and c == contexts[0]:
                        uploaded_attempt = attempt
                        # The callback used up the remaining observation lifetime.
                        # No channel timeout and no replacement send attempt.
                        DatabaseLedger(path).step(fixture="expire")
                    await authorize(step)
                receipt = await actual(chat, part, raw, attempt, hosts, check_route, after_callback)
                assert provider.calls[-1]["params"]["toId"] == chat
                if c == contexts[1] and part == "image" and first_claim:
                    assert len(provider.queries) > first_claim[1]
                if expired and c == contexts[0] and part == "image":
                    assert member_expired and attempt == uploaded_attempt
                calls.append((c["target"], part, attempt))
                return receipt

            provider.adapter.send_resident_arrival = record
            ledger = DatabaseLedger(path)
            original_step = ledger.step
            expired = False
            member_expired = False
            uploaded_attempt = None
            first_claim = None

            def step(operation, **value):
                nonlocal expired, member_expired, first_claim
                if (operation == "begin" and value["phase"] == "formal" and value["part"] == "image"
                        and value["case_ref"] == contexts[1]["case_ref"]):
                    if first_claim is None:
                        first_claim = (value, len(provider.queries))
                        original_step(fixture="expire", member=True, member_only=True, index=1)
                    else:
                        assert first_claim[0] == value and len(provider.queries) > first_claim[1]
                if (not member_expired and operation == "verify_formal" and value["part"] == "image"
                        and value["case_ref"] == contexts[0]["case_ref"] and value["attempt"] == uploaded_attempt):
                    member_expired = True
                    original_step(fixture="expire", member=True, member_only=True)
                if (not expired and operation == "begin" and value["phase"] == "formal"
                        and value["part"] == "image" and value["case_ref"] == contexts[0]["case_ref"]):
                    # Preparation and file verification consumed the observation
                    # before the first formal claim. No attempt exists yet.
                    expired = True
                    original_step(fixture="expire", member=True)
                return original_step(operation, **value)

            ledger.step = step
            service = ArrivalService(ledger, Provider(contexts), provider.sender, root, refresh_stale=True)
            with Server(root / "host.sock", ArrivalHost(root / "grants.json", service)) as server:
                ready.set()
                try:
                    await asyncio.to_thread(server.serve_forever)
                finally:
                    await provider.gateway.stop()

    asyncio.run(serve())


async def joint_delivery(path, current):
    """One actual local PMS phase, with only Feishu and the QiWe service simulated."""
    target, chat = current["target"], current["conversation"]
    routes = {current["building"]: target}
    with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
        root = Path(directory).resolve()
        grants = root / "grants.json"
        grants.write_text(json.dumps({"profiles": {"erhua": {"capability": "resident_arrival.forward", "enabled": True,
                          "worker_enabled": True, "routes": routes, "formal_routes": routes}}}))
        grants.chmod(0o600)
        gateway = SimulatedQiWe()
        await gateway.start(stack, root, {target: {"namespace": current["namespace"], "conversation_ref": chat}})
        drafts = []
        async def simulate_model(**kwargs):
            payload = json.loads(kwargs["messages"][1]["content"])
            assert set(payload) == {"phase", "about", "sample"}
            assert payload["phase"] == current["phase"]
            drafts.append(payload)
            text = ("{name}{arrival}。{about}见到面时，和新邻居打个招呼吧！" if payload["phase"] == "preview"
                    else "欢迎{name}，{arrival}，很高兴成为邻居！")
            return types.SimpleNamespace(text=text)
        gateway.adapter._arrival_llm = types.SimpleNamespace(acomplete=simulate_model)
        try:
            current["available"] = True
            service = ArrivalService(DatabaseLedger(path), Provider([current]), gateway.sender, root, refresh_stale=True)
            host = ArrivalHost(grants, service)
            send = gateway.adapter.send_resident_arrival
            parts = []

            async def record(destination, part, data, attempt, hosts, check_route, authorize):
                assert destination == chat
                gateway.receipt = {"isSendSuccess": 1, "msgUniqueIdentifier": "receipt-" + attempt, "toId": chat}
                receipt = await send(destination, part, data, attempt, hosts, check_route, authorize)
                assert gateway.calls[-1]["params"]["toId"] == chat
                parts.append((part, data))
                return receipt

            gateway.adapter.send_resident_arrival = record
            result = await asyncio.to_thread(host.once)
            if current.get("after_replay"):
                assert result == [] and not parts and not gateway.uploads and not gateway.calls and not drafts
                print(json.dumps({"empty_after_replay": True}))
                return
            assert result == [{"case_ref": current["case_ref"], "status": "complete"}], result
            assert await asyncio.to_thread(host.once) == []
            assert len(gateway.calls) == len(parts) == 2 and parts[0] == ("image", PNG) and parts[1][0] == "text"
            assert len(drafts) == 1, drafts
            text = parts[1][1].decode()
            if current["phase"] == "preview":
                y, m, d = map(int, current["arrival_date"].split("-"))
                assert text.startswith(f"模拟recJoint预计于{y}年{m}月{d}日入住。") and "13800138000" not in text
                assert not gateway.queries
            else:
                assert text == "欢迎模拟recJoint，已经入住，很高兴成为邻居！"
                assert set(gateway.queries) == {chat}
            print(json.dumps({"phase": current["phase"], "target": target}))
        finally:
            await gateway.gateway.stop()


def main():
    contexts = json.loads(sys.argv[2])
    ledger = DatabaseLedger(sys.argv[1])
    mp = multiprocessing.get_context('spawn')
    with tempfile.TemporaryDirectory() as directory, mp.Manager() as manager:
        root = Path(directory)
        sender = Sender(contexts)
        sender.calls = manager.list()
        replacement = None
        grants = root / "grants.json"
        token = "c" * 64
        credentials = root / "credential"
        credentials.write_text(token)
        credentials.chmod(0o600)
        turn = {"platform": "qiwe", "chat_type": "group", "chat_id": contexts[0]["conversation"],
                "sender_id": "simulated-steward", "message_id": "simulated-arrival-request"}
        config = {"profiles": {"erhua": {"capability": "resident_arrival.forward", "enabled": True, "worker_enabled": True,
                    "peer_uid": os.geteuid(), "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                    "operators": [turn], "routes": {c["building"]: c["target"] for c in contexts}}}}

        def save():
            grants.write_text(json.dumps(config))
            grants.chmod(0o600)
        tick_token = 'd' * 64
        config['profiles']['erhua'].update(scheduler_uid=os.geteuid(), scheduler_token_sha256=hashlib.sha256(tick_token.encode()).hexdigest())
        save()
        tick_key = root / 'tick-credential'
        tick_key.write_text(tick_token)
        tick_key.chmod(0o600)
        tick_cfg = root / 'trigger.json'
        tick_cfg.write_text(json.dumps({'enabled': True, 'server_uid': os.geteuid(), 'socket': str(root / 'host.sock'), 'credential_file': str(tick_key)}))
        tick_cfg.chmod(0o600)

        hermes = ROOT.parents[1] / 'runtime' / 'hermes'
        job = json.loads((hermes / 'cron/erhua/resident-arrival.job.json').read_text())
        assert job['enabled'] is False and job['no_agent'] is True and job['deliver'] == 'local' and job['origin'] is None
        script = root / job['script']
        script.write_text((hermes / 'scripts' / job['script']).read_text().replace('/opt/qintopia/resident-arrival/release/skills/resident-arrival/arrival_host.py', shlex.quote(str(ROOT / 'arrival_host.py'))).replace('/etc/qintopia/resident-arrival-trigger/client.json', shlex.quote(str(tick_cfg))))
        script.chmod(0o700)

        def tick(expected=0):
            result = subprocess.run([str(script)], capture_output=True, timeout=20)
            assert result.returncode == expected and not result.stdout and not result.stderr, result

        sources = [OrderSource(sys.argv[3], c['arrival_date'], c['building'], n) for n, c in enumerate(contexts)]
        source = sources[0]
        for n, src in enumerate(sources):
            ledger.step(fixture='wire', wire=src.response(), root=src.root, index=n)
        def check_in(n):
            sources[n].check_in()
            ledger.step(fixture="check_in", index=n)
            ledger.step(fixture="wire", wire=sources[n].response(), root=sources[n].root, index=n)

        service = ArrivalService(ledger, Provider(contexts), sender, root, refresh_stale=True)
        host = ArrivalHost(grants, service)
        server = Server(root / "host.sock", host)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        spec = importlib.util.spec_from_file_location("arrival_pg_plugin", ROOT / "__init__.py")
        plugin = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(plugin)
        variables = {"HERMES_SESSION_" + k: ContextVar(k) for k in ("PROFILE", "PLATFORM", "CHAT_TYPE", "CHAT_ID", "USER_ID", "MESSAGE_ID")}
        for key, value in {"PROFILE": "erhua", "PLATFORM": "qiwe", "CHAT_TYPE": "group", "CHAT_ID": turn["chat_id"],
                           "USER_ID": turn["sender_id"], "MESSAGE_ID": turn["message_id"]}.items():
            variables["HERMES_SESSION_" + key].set(value)
        gateway = types.ModuleType("gateway")
        gateway.session_context = types.SimpleNamespace(_VAR_MAP=variables)
        class Registry:
            def __init__(self):
                self.tools = {}
            def register_tool(self, **value):
                self.tools[value["name"]] = value["handler"]
        env = {"QINTOPIA_RESIDENT_ARRIVAL_TOOL_ENABLE": "1", "QINTOPIA_RESIDENT_ARRIVAL_SOCKET": str(root / "host.sock"),
               "QINTOPIA_RESIDENT_ARRIVAL_SERVER_UID": str(os.geteuid()), "QINTOPIA_RESIDENT_ARRIVAL_CREDENTIAL_FILE": str(credentials)}
        try:
            with patch.dict(os.environ, env), patch.dict(sys.modules, {"gateway": gateway}):
                mounted = Registry()
                plugin.register(mounted)
                # Missing and out-of-room cases must be indistinguishable
                # before a source refresh, even with both grants present.
                for inaccessible in (contexts[1]["case_ref"], "00000000-0000-4000-8000-000000000000"):
                    denied = json.loads(mounted.tools["qintopia_resident_arrival"]({"case_ref": inaccessible}))
                    assert denied == {"ok": False, "error": "not_authorized"}, denied
                assert not sender.calls and not source.reads and not sources[1].reads
                routes = config['profiles']['erhua']['routes']
                revoked_building = contexts[0]['building']
                revoked_target = routes.pop(revoked_building)
                save()
                denied = json.loads(mounted.tools['qintopia_resident_arrival']({'case_ref': contexts[0]['case_ref']}))
                assert denied == {'ok': False, 'error': 'not_authorized'}, denied
                sources[1].mode = 'new_revision'
                tick(expected=3)
                assert not sender.calls and not source.reads
                assert sources[1].reads == [('new_revision', True)]
                sources[1].mode = 'same'
                tick(expected=3)
                tick(expected=3)
                assert [call[:2] for call in sender.calls] == [(contexts[1]['target'], 'text')]
                routes[revoked_building] = revoked_target
                save()
                result = json.loads(mounted.tools["qintopia_resident_arrival"]({"case_ref": contexts[0]["case_ref"]}))
                assert result.get("ok") and result["result"]["status"] == "awaiting_card", result
                assert result["result"]["phase"] == "preview"
                tick()
                assert [c[1] for c in sender.calls] == ["text", "text"]
                tick()
                assert len(sender.calls) == 2 and source.reads == [('same', True)]
                source.reads.clear()
                ledger.step(fixture="card", index=0)
                contexts[0]["available"] = True
                source.mode = 'moved'
                tick(expected=3)
                assert source.reads == [('moved', True)] and len(sender.calls) == 2
                ledger.step(fixture='expire')
                for mode in ('unavailable', 'stale', 'new_revision', 'moved', 'cancelled'):
                    source.mode = mode
                    tick(expected=3)
                    assert len(sender.calls) == 2 and source.reads[-1] == (mode, True), (mode, sender.calls, source.reads)
                source.mode = 'same'
                server.shutdown()
                server.server_close()
                thread.join()
                ready = mp.Event()
                contexts[1]["available"] = True
                replacement = mp.Process(target=restarted_host, args=(root, sys.argv[1], contexts, sender.calls, ready))
                replacement.start()
                assert ready.wait(10), 'isolated host did not restart'
                config["profiles"]["erhua"]["enabled"] = False
                save()
                os.environ["QINTOPIA_RESIDENT_ARRIVAL_TOOL_ENABLE"] = "0"
                unmounted = Registry()
                plugin.register(unmounted)
                assert not unmounted.tools
                assert json.loads(plugin.handle({"case_ref": contexts[1]["case_ref"]}))["error"] == "tool_disabled"
                revoked = request_host({"case_ref": contexts[1]["case_ref"]}, "erhua", turn,
                    socket_path=str(root / "host.sock"), server_uid=os.geteuid(), credential_file=credentials)
                assert revoked.get("error") == "not_authorized", revoked
                check_in(1)
                ready = Provider([{**c, "available": True} for c in contexts])
                material = ready.arrival_material(contexts[1]["record"], card_name="模拟原卡列")
                ledger.step(fixture="archive", material=material["card_material"], digest=hashlib.sha256(PNG).hexdigest())
                try:
                    ledger.step("context", profile="erhua", phase="formal", case_ref=contexts[1]["case_ref"])
                except ArrivalError as blocked:
                    assert blocked.code == "arrival_phase_conflict", blocked
                else:
                    raise AssertionError("formal request overtook the late preview")
                tick(expected=1)
                assert host.once() == [] and len(sender.calls) == 2
                config["profiles"]["erhua"]["enabled"] = True
                os.environ["QINTOPIA_RESIDENT_ARRIVAL_TOOL_ENABLE"] = "1"
                routes.pop(revoked_building)
                save()
                remounted = Registry()
                plugin.register(remounted)
                # A manual completion in the correct room must report the
                # late preview receipt even without a formal route. Another
                # call is a new request, now for the unauthorized formal phase.
                second_chat = contexts[1]["conversation"]
                config["profiles"]["erhua"]["operators"].append(dict(turn, chat_id=second_chat))
                save()
                variables["HERMES_SESSION_CHAT_ID"].set(second_chat)
                variables["HERMES_SESSION_MESSAGE_ID"].set("simulated-late-preview")
                run = remounted.tools["qintopia_resident_arrival"]
                args = {"case_ref": contexts[1]["case_ref"]}
                preview = json.loads(run(args))
                assert [call[1] for call in sender.calls] == ["text", "text", "image"]
                assert preview == {"ok": True, "result": {"phase": "preview", "status": "complete",
                    "parts": {"text": "sent", "image": "sent"}}}, preview
                variables["HERMES_SESSION_MESSAGE_ID"].set("simulated-formal-without-grant")
                blocked = json.loads(run(args))
                assert blocked == {"ok": False, "error": "not_authorized"}, blocked
                variables["HERMES_SESSION_CHAT_ID"].set(turn["chat_id"])
                variables["HERMES_SESSION_MESSAGE_ID"].set("simulated-other-room")
                tick(expected=3)
                tick(expected=3)
                assert [call[:2] for call in sender.calls] == [(contexts[1]['target'], 'text'),
                    (contexts[0]['target'], 'text'), (contexts[1]['target'], 'image')]
                assert source.reads == [(mode, True) for mode in ('moved', 'unavailable', 'stale', 'new_revision', 'moved', 'cancelled')]
                # This building has checked in. It can finish the late preview card,
                # but cannot use its preview grant to deliver the formal pair.
                denied = json.loads(remounted.tools["qintopia_resident_arrival"]({"case_ref": contexts[1]["case_ref"]}))
                assert denied.get("error") == "not_authorized", denied
                config["profiles"]["erhua"]["formal_routes"] = dict(routes)
                save()
                tick(expected=3)
                # The other building is still blocked. A member-only expiry
                # must recover in this first round, not on a new scheduled run.
                assert len(sender.calls) == 5, sender.calls[:]
                tick(expected=3)
                assert [c[:2] for c in sender.calls[3:]] == [(contexts[1]["target"], "image"), (contexts[1]["target"], "text")], sender.calls[:]
                # Profile and operator are authorized, but the current group
                # must not even learn the status of the other building.
                other = json.loads(remounted.tools["qintopia_resident_arrival"]({"case_ref": contexts[1]["case_ref"]}))
                assert other == {"ok": False, "error": "not_authorized"}, other
                variables["HERMES_SESSION_CHAT_ID"].set(second_chat)
                variables["HERMES_SESSION_MESSAGE_ID"].set("simulated-second-request")
                done = json.loads(remounted.tools["qintopia_resident_arrival"]({"case_ref": contexts[1]["case_ref"]}))
                assert done.get("ok") and done["result"]["phase"] == "formal", done
                assert done.get("ok") and done["result"]["status"] == "complete", done
                routes[revoked_building] = revoked_target
                save()
                source.reads.clear()
                tick()
                assert source.reads == [('same', True)] * 2, source.reads
                assert sender.calls[-1][:2] == (contexts[0]['target'], 'image')
                check_in(0)
                tick(expected=3)
                assert len(sender.calls) == 6
                config["profiles"]["erhua"]["formal_routes"] = dict(routes)
                save()
                source.reads.clear()
                tick()
                # Entry, pre-claim expiry, in-flight PMS expiry and member-only expiry.
                assert source.reads == [('same', True)] * 4, source.reads
                tick()
                assert [c[:2] for c in sender.calls[6:]] == [(contexts[0]["target"], "image"), (contexts[0]["target"], "text")]
                ledger.step(fixture="card", index=0, replace=True)
                host.once()
                assert len(sender.calls) == len({c[2] for c in sender.calls}) == 8
        finally:
            if thread.is_alive():
                server.shutdown()
                server.server_close()
                thread.join()
            if replacement is not None:
                replacement.terminate()
                replacement.join(5)
            for src in sources:
                src.close()
        print(json.dumps({"sent_parts": [c[1] for c in sender.calls], "targets": [c["target"] for c in contexts],
                          "profile_lifecycle": "mount-unmount-remount"}))


if __name__ == "__main__":
    if sys.argv[3] == "--joint":
        asyncio.run(joint_delivery(sys.argv[1], json.loads(sys.argv[2])))
    else:
        main()
