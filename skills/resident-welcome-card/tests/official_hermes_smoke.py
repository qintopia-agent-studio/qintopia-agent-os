"""Discover and call the extracted release with an actual Hermes checkout and a simulated store."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
from threading import Thread
from unittest.mock import patch


def check(core, release, profile):
    package = (release / "skills/resident-welcome-card").resolve(strict=True)
    core = core.resolve(strict=True)
    # Load business/host code and fixtures from the release being verified, never the checkout.
    sys.path[:0] = [str(core), str(package), str(package / "tests")]
    from service import WelcomeCardService
    from support import MemoryLedger, MemoryProvider, PNG
    from welcome_host import Server, WelcomeHost

    with tempfile.TemporaryDirectory(prefix="wch-") as directory:
        root = Path(directory).resolve()
        template = json.loads((package / "profiles" / (profile + ".json")).read_text())
        home = root / "hermes/profiles" / profile
        plugins = home / "plugins"
        plugins.mkdir(parents=True)
        (plugins / "resident-welcome-card").symlink_to(package, target_is_directory=True)
        (home / "config.yaml").write_text("plugins:\n  enabled: [resident-welcome-card]\n")
        bundled = root / "bundled"
        bundled.mkdir()
        token = secrets.token_hex(32)
        credential = root / "credential"
        credential.write_text(token)
        credential.chmod(0o600)
        policy = root / "grants"
        policy.write_text(json.dumps({"profiles": {profile: {
            "peer_uid": os.geteuid(), "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
            "application_scope": template["application_scope"], "delivery": template["delivery"],
            "operators": [{"platform": "wecom", "chat_type": "direct", "chat_id": "private",
                           "sender_id": "operator", "applications": ["recExampleABC"], "send_targets": []}],
        }}}))
        policy.chmod(0o600)
        sock = root / "wc.sock"
        provider = MemoryProvider()
        service = WelcomeCardService(MemoryLedger(), provider, provider.render, provider, root / "spool", "test")
        settings = {"HOME": str(root), "HERMES_HOME": str(home), "HERMES_BUNDLED_PLUGINS": str(bundled),
                    "PATH": os.defpath, "QINTOPIA_WELCOME_CARD_SOCKET": str(sock),
                    "QINTOPIA_WELCOME_CARD_DELIVERY": template["delivery"],
                    "QINTOPIA_WELCOME_CARD_SERVER_UID": str(os.geteuid()),
                    "QINTOPIA_WELCOME_CARD_CREDENTIAL_FILE": str(credential)}
        with patch.dict(os.environ, settings, clear=True), Server(sock, WelcomeHost(policy, service)) as server:
            from gateway import session_context
            from hermes_cli.plugins import discover_plugins, unload_plugins
            from tools.registry import registry

            tool = "qintopia_welcome_card"
            discover_plugins()
            assert registry.get_entry(tool) is None, "tool registered before Profile opt-in"
            os.environ["QINTOPIA_WELCOME_CARD_TOOL_ENABLE"] = "1"
            discover_plugins(force=True)
            assert registry.get_tool_names_for_toolset(tool) == [tool], "Hermes did not register the welcome tool"
            entry = registry.get_entry(tool)
            assert Path(entry.handler.__code__.co_filename).resolve() == package / "__init__.py"
            properties = entry.schema["parameters"]["properties"]
            assert ("target" in properties) == (template["delivery"] == "conditional")
            command = {"application_ref": "recExampleABC"}
            assert json.loads(registry.dispatch(tool, command))["error"] == "trusted_context_required"
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
            thread.start()
            tokens = session_context.set_session_vars(profile=profile, platform="wecom", chat_type="dm",
                                                       chat_id="private", user_id="operator", message_id="simulated")
            try:
                result = json.loads(registry.dispatch(tool, command))
                assert result["ok"] and result["result"]["card_status"] == "stored", result
                assert result["result"]["delivery_status"] == "not_requested" and provider.appends == 1
                other_tools = set(registry.get_all_tool_names()) - {tool}
                os.environ.pop("QINTOPIA_WELCOME_CARD_TOOL_ENABLE")
                assert unload_plugins("resident-welcome-card"), "could not unload the Profile plugin"
                assert registry.get_entry(tool) is None
                assert json.loads(entry.handler(command))["error"] == "tool_disabled"
                assert set(registry.get_all_tool_names()) == other_tools

                os.environ["QINTOPIA_WELCOME_CARD_TOOL_ENABLE"] = "1"
                discover_plugins(force=True)
                restored = json.loads(registry.dispatch(tool, command))
                assert restored == result and provider.appends == 1 and not provider.sends
                from gateway.platforms.event import MessageEvent
                from gateway.session import Platform, SessionSource
                from hermes_cli.lifecycle import invoke_hook

                subjects = json.loads(policy.read_bytes())
                subjects["profiles"][profile]["operators"][0].update(
                    manual_delivery="operations", send_targets=["staff"])
                policy.write_text(json.dumps(subjects))
                provider.manual_route = lambda target: "operations" if target == "staff" else None
                text = "请给recExampleABC做一张欢迎卡"
                origin = SessionSource(platform=Platform("wecom"), chat_id="private", chat_type="dm",
                                       user_id="operator", message_id="simulated", profile=profile)
                packet = {"body": {"msgtype": "text", "chattype": "single", "chatid": "private",
                                   "from": {"userid": "operator"}, "msgid": "simulated", "text": {"content": text}}}
                event = MessageEvent(text=text, source=origin, raw_message=packet, message_id="simulated")
                invoke_hook("pre_gateway_dispatch", event=event, gateway=None, session_store=None)
                request = {**command, "mode": "send_if_allowed", "target": "staff"}
                manual = json.loads(registry.dispatch(tool, request))
                assert manual["ok"] and manual["result"]["delivery_status"] == "sent", manual
                assert json.loads(registry.dispatch(tool, request)) == manual
                assert provider.sent_items == ["模拟申请通知", PNG, "模拟原欢迎语"] and provider.appends == 1
            finally:
                session_context.clear_session_vars(tokens)
                server.shutdown()
                thread.join()
            print(f"Hermes restored {profile}'s tool, reused one simulated card and delivered three distinct simulated messages once.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core-dir", type=Path, required=True)
    parser.add_argument("--release-root", type=Path, required=True)
    parser.add_argument("--profile", choices=("silaoshi", "anan"), default="silaoshi")
    options = parser.parse_args()
    check(options.core_dir, options.release_root, options.profile)
