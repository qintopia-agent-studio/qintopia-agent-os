import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from test_profile_access import plugin
from adapters import RegisteredWeComSender
from support import PNG


class GatewayTest(IsolatedAsyncioTestCase):
    def test_gateway_rejects_mixed_targets_and_mismatched_permissions(self):
        route = {"namespace": "test", "conversation_ref": "group", "internal_only": True,
                 "allowed_profiles": ["silaoshi"], "manual_delivery": "operations"}
        config = {"gateway": {"socket": "/run/example.sock", "uid": os.getuid()}}
        for name, extra in (("general", dict(route, internal_only=False)),
                            ("alias", route),
                            ("internal-media", route),
                            ("internal-media", dict(route, manual_delivery="requested_media", conversation_ref="other")),
                            ("internal-media", dict(route, manual_delivery="requested_media", allowed_profiles=["anan"]))):
            with self.subTest(name=name, route=extra), self.assertRaises(ValueError):
                RegisteredWeComSender({**config, "targets": {"internal-ops": route, name: extra}})

    async def test_gateway_rejects_wrong_target_part_or_incomplete_header(self):
        module = plugin()
        gateway = module.GatewayDelivery({"socket": "/run/example.sock", "service_uid": os.getuid() + 1,
                                          "conversation_ref": "group"})
        gateway.adapter = SimpleNamespace(is_connected=True, _send_proactive_markdown=AsyncMock(return_value={"errcode": 1}))
        header = {"target": "internal-ops", "chat": "group", "part": "text", "size": 1}
        for invalid in (dict(header, target="general"), dict(header, target="internal-media"),
                        dict(header, chat="other"), dict(header, extra="unexpected")):
            with self.subTest(header=invalid), self.assertRaises(ValueError):
                reader = asyncio.StreamReader()
                reader.feed_data(json.dumps(invalid).encode() + b"\nx")
                reader.feed_eof()
                await gateway.dispatch(reader)
        reader = asyncio.StreamReader()
        reader.feed_data(json.dumps(header).encode())
        reader.feed_eof()
        with self.assertRaises(ValueError):
            await gateway.dispatch(reader)
        gateway.adapter._send_proactive_markdown.assert_not_awaited()

    async def test_single_live_adapter_handles_bundle_and_rejects_wrong_target(self):
        module = plugin()
        with tempfile.TemporaryDirectory() as root:
            path = str(Path(root).resolve() / "relay.sock")
            receipt = {"errcode": 0, "req": "ack"}
            adapter = SimpleNamespace(is_connected=True, _send_proactive_markdown=AsyncMock(return_value=receipt),
                                      _payload_req_id=lambda reply: reply["req"],
                                      _upload_media_bytes=AsyncMock(return_value={"media_id": "file"}),
                                      _send_media_message=AsyncMock(return_value=receipt))
            binding = Path(root).resolve() / "gateway.json"
            binding.write_text(json.dumps(dict(socket=path, service_uid=os.getuid()+1, conversation_ref="group")))
            binding.chmod(0o600)
            hooks = {}
            ctx = SimpleNamespace(register_platform_handler=lambda name, fn: hooks.update({name: fn}),
                                  register_hook=lambda name, fn: hooks.update({name: fn}),
                                  register_tool=lambda **kw: None)
            with patch.dict(os.environ, {"QINTOPIA_WELCOME_CARD_TOOL_ENABLE":"1",
                                         "QINTOPIA_WELCOME_GATEWAY_CONFIG": str(binding)}):
                module.register(ctx)
            gateway = hooks["wecom"].__self__
            hooks["wecom"](None, adapter)
            try:
                for _ in range(50):
                    if os.path.exists(path):
                        break
                    await asyncio.sleep(.01)
                route = {"namespace": "test", "conversation_ref": "group", "internal_only": True,
                         "allowed_profiles": ["silaoshi"], "manual_delivery": "operations"}
                sender = RegisteredWeComSender({"gateway": {"socket": path, "uid": os.getuid()},
                    "targets": {"internal-ops": route, "internal-media": dict(route, manual_delivery="requested_media"),
                                "internal-auto": dict(route, manual_delivery="automatic", allowed_profiles=["intake"],
                                                      created_after_ms=1800000000000)}})
                self.assertIsNone(sender.target_binding("internal-auto", "silaoshi"))
                self.assertEqual(sender.target_binding("internal-auto", "intake"), ("test", "group"))
                self.assertIsNone(sender.target_binding("internal-media", "intake"))
                image = Path(root).resolve() / "card.png"
                image.write_bytes(PNG)
                with self.assertRaises((ValueError, OSError)):
                    await asyncio.to_thread(sender, "internal-ops", "text", "错误身份", "attempt")
                adapter._send_proactive_markdown.assert_not_awaited()
                gateway.uid = os.getuid()
                reader, writer = await asyncio.open_unix_connection(path)
                try:
                    writer.write(b" " * 1025)
                    await writer.drain()
                    self.assertEqual(await asyncio.wait_for(reader.read(1), 2), b"")
                finally:
                    writer.close()
                    await writer.wait_closed()
                with self.assertRaises(ValueError):
                    await asyncio.to_thread(sender, "internal-media", "text", "拒绝", "attempt")
                adapter._send_proactive_markdown.assert_not_awaited()
                for part, content in [("text","申请"), ("image",image), ("text","欢迎")]:
                    self.assertEqual(await asyncio.to_thread(sender, "internal-ops", part, content, "attempt"), "ack")
                adapter._upload_media_bytes.assert_awaited_once_with(PNG, "image", "welcome.png")
                self.assertEqual(adapter._send_proactive_markdown.await_count, 2)
                photo = Path(root).resolve() / "photo.jpg"
                photo.write_bytes(b"simulated photo" * 256)
                self.assertEqual(await asyncio.to_thread(sender, "internal-media", "photo", photo, "attempt"), "ack")
                adapter._upload_media_bytes.assert_awaited_with(photo.read_bytes(), "image", "photo.jpg")
                # A subsequent group callback must still reach the original registered handler.
                text = "帮我做一下啊 模拟小林的小卡片"
                body = {"text":{"content":text}, "from":{"userid":"operator"}, "msgid":"next",
                        "msgtype":"text", "chattype":"group", "chatid":"group"}
                source = SimpleNamespace(platform="wecom", chat_type="group", chat_id="group",
                                         user_id="operator", is_bot=False, profile="silaoshi")
                hooks["pre_gateway_dispatch"](SimpleNamespace(source=source, text=text, raw_message={"body":body},
                    message_id="next", timestamp=datetime.now(timezone.utc), internal=False, allow_gateway_control=True))
                self.assertEqual(module._inbound[("silaoshi","group","group","operator","next")]["text"], text)
                with self.assertRaises((ValueError, OSError)):
                    await asyncio.to_thread(sender.send_gateway, "other", "text", "拒绝")
                adapter._send_proactive_markdown.return_value = {"errcode":846609}
                with self.assertRaises((ValueError, OSError)):
                    await asyncio.to_thread(sender, "internal-ops", "text", "未确认", "attempt")
                self.assertEqual(adapter._send_proactive_markdown.await_count, 3)
            finally:
                gateway.server.cancel()
                await asyncio.gather(gateway.server, return_exceptions=True)
