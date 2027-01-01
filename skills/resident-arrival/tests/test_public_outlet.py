"""Run the shared text protocol behind the real private arrival outlet."""
import asyncio
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from simulated_qiwe import SimulatedQiWe, service


class OutletTests(SimulatedQiWe, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.target = str(uuid4())
        await self.start(stack, root, {self.target: {"namespace": "simulated-qiwe", "conversation_ref": "building-1"}})
        self.addAsyncCleanup(self.gateway.stop)

    async def submit(self, text="欢迎成为邻居。"):
        return await asyncio.to_thread(self.sender.deliver, self.target, "text", text, str(uuid4()),
                                       service.sha(text.encode()), lambda: None)

    async def test_roster_post_accepts_only_transport_options_and_exactly_one_room(self):
        member = service.sha(b"synthetic-resident")
        self.assertTrue(await self.adapter.arrival_member_present("building-1", member))
        room = {"roomId": "building-1", "memberList": [{"userId": "synthetic-resident"}]}
        self.rooms = [room, room]
        self.assertFalse(await self.adapter.arrival_member_present("building-1", member))
        self.assertEqual(self.queries, ["building-1", "building-1"])
        self.assertEqual(self.calls, [])

    async def test_uses_common_wire_and_requires_unique_id(self):
        self.receipt["msgServerId"] = "123"
        with patch.object(self.adapter, "_submit_text", wraps=self.adapter._submit_text) as post:
            self.assertEqual(await self.submit(), "simulated-message")
            post.assert_awaited_once()
            for receipt in ({"msgServerId": "123", "isSendSuccess": 1},
                            {**self.receipt, "guid": "other"}, {**self.receipt, "toId": "other"},
                            b'{"code":0,"data":{"isSendSuccess":0,"isSendSuccess":1,"msgUniqueIdentifier":"x"}}'):
                self.receipt = receipt
                with self.assertRaises((ValueError, ConnectionError)):
                    await self.submit()
            self.assertEqual(post.await_count, 5)
        self.assertEqual(len(self.calls), 5)

    async def test_explicit_pre_submit_failure_is_the_only_releasable_result(self):
        for marker, error in (({"outcome": "not_submitted"}, service.BeforeCommit),
                              ({"outcome": "unknown"}, ValueError), ({"dryRun": True}, ValueError)):
            with patch.object(self.adapter, "_submit_text", return_value=SimpleNamespace(success=False, raw_response=marker)):
                with self.assertRaises(error):
                    await self.submit()
        self.assertEqual(self.calls, [])

    async def test_draft_uses_bound_model_and_does_not_submit(self):
        text = "欢迎{name}，{arrival}，见面聊！"
        self.adapter._arrival_llm = SimpleNamespace(acomplete=AsyncMock(return_value=SimpleNamespace(text=text)))
        value = await asyncio.to_thread(self.sender.draft, self.target, "formal", None, False)
        self.assertEqual(value, text)
        self.assertEqual((self.calls, self.queries, self.uploads), ([], [], []))

    async def test_no_intro_before_image_and_staging_is_not_a_group_send(self):
        checks = []
        await asyncio.to_thread(self.sender.deliver, self.target, "image", self.image, str(uuid4()),
                                service.sha(self.image.read_bytes()), lambda: checks.append(len(self.calls)),
                                paired_text="很高兴成为邻居。")
        self.assertEqual(checks, [0, 0, 0])
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("很高兴成为邻居", str(self.calls[0]))
        await self.submit("很高兴成为邻居。")
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[1]["method"], "/msg/sendHyperText")
