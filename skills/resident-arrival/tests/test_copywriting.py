import asyncio
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

spec = importlib.util.spec_from_file_location("arrival_editor", Path(__file__).resolve().parents[1] / "__init__.py")
editor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(editor)


class EditorTests(unittest.TestCase):
    def test_model_gets_only_public_structure_and_never_controls_facts(self):
        llm = SimpleNamespace(acomplete=AsyncMock())
        for phase, sample in (("preview", "邻居们，{name}{arrival}，见面一起聊聊呀！"),
                              ("formal", "欢迎{name}！{arrival}，{about}很高兴成为邻居。")):
            llm.acomplete.return_value = SimpleNamespace(text=sample)
            request = {"phase": phase, "sample": sample, "about": phase == "formal"}
            self.assertEqual(asyncio.run(editor.draft(llm, request)), sample)
            self.assertEqual(json.loads(llm.acomplete.await_args.kwargs["messages"][1]["content"]), request)
            with self.assertRaises(ValueError):
                asyncio.run(editor.draft(llm, {**request, "record": "隐私"}))
        self.assertEqual(llm.acomplete.await_count, 2)
        for extra in ("已经入住", "预计明天入住", "住二楼", "房间三〇一", "电话", "３楼", "\u202e", "\u200b", "\ue000"):
            llm.acomplete.return_value = SimpleNamespace(text=sample + extra)
            with self.assertRaises(ValueError):
                asyncio.run(editor.draft(llm, request))
        for text in ("", "{name}{arrival}已入住", "加我微信{name}{arrival}", "欢迎{name}{arrival} {about} 2026",
                     "欢迎{name}{name}{arrival}", "欢迎{name}{arrival}{about}{other}", "欢迎{name}{arrival}"):
            llm.acomplete.return_value = SimpleNamespace(text=text)
            with self.assertRaises(ValueError):
                asyncio.run(editor.draft(llm, request))

    def test_independent_mount_and_bound_context(self):
        ctx = Mock()
        turn = {"platform": "qiwe", "chat_type": "group", "chat_id": "one",
                "sender_id": "simulated", "message_id": "first"}
        broker = Mock()
        broker.socket_call.return_value = {"ok": True, "result": {"style_version": 0}}
        with patch.dict(os.environ, {"QINTOPIA_RESIDENT_ARRIVAL_EDITOR_ENABLE": "0",
                                     "QINTOPIA_FOUNDATION_GATEWAY_ID": "bound"}):
            editor.register_style(ctx, lambda: ("erhua", turn))
            ctx.register_tool.assert_not_called()
            os.environ["QINTOPIA_RESIDENT_ARRIVAL_EDITOR_ENABLE"] = "1"
            with patch.object(editor.importlib.util, "module_from_spec", return_value=broker), \
                    patch.object(editor.importlib.util, "spec_from_file_location", return_value=Mock()):
                editor.register_style(ctx, lambda: ("erhua", turn))
            handle = ctx.register_tool.call_args.kwargs["handler"]
            self.assertTrue(json.loads(handle({"action": "show"}))["ok"])
            self.assertEqual(broker.socket_call.call_args.args[0]["trusted_context"], {**turn, "gateway_id": "bound"})
            for data in ({"action": "show", "chat_id": "two"}, {"action": "send"},
                         {"action": "confirm", "sample_ref": "bad", "expected_version": 1}):
                self.assertFalse(json.loads(handle(data))["ok"])
            turn["chat_type"] = "direct"
            self.assertFalse(json.loads(handle({"action": "show"}))["ok"])
            turn["chat_type"] = "group"
            os.environ["QINTOPIA_RESIDENT_ARRIVAL_EDITOR_ENABLE"] = "0"
            self.assertFalse(json.loads(handle({"action": "show"}))["ok"])
            broker.socket_call.assert_called_once()
