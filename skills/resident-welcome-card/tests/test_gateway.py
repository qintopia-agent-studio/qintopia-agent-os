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
                sender = RegisteredWeComSender({"gateway": {"socket": path, "uid": os.getuid()},
                    "targets": {"ops": {"namespace": "test", "conversation_ref": "group",
                                       "allowed_profiles": ["silaoshi"], "manual_delivery": "operations"}}})
                image = Path(root).resolve() / "card.png"
                image.write_bytes(PNG)
                with self.assertRaises((ValueError, OSError)):
                    await asyncio.to_thread(sender, "ops", "text", "错误身份", "attempt")
                adapter._send_proactive_markdown.assert_not_awaited()
                gateway.uid = os.getuid()
                for part, content in [("text","申请"), ("image",image), ("text","欢迎")]:
                    self.assertEqual(await asyncio.to_thread(sender, "ops", part, content, "attempt"), "ack")
                adapter._upload_media_bytes.assert_awaited_once_with(PNG, "image", "welcome.png")
                self.assertEqual(adapter._send_proactive_markdown.await_count, 2)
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
                    await asyncio.to_thread(sender, "ops", "text", "未确认", "attempt")
                self.assertEqual(adapter._send_proactive_markdown.await_count, 3)
            finally:
                gateway.server.cancel()
                await asyncio.gather(gateway.server, return_exceptions=True)
