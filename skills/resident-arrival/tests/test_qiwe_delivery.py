"""Exercise the real local socket with a simulated provider, never a network session."""
import asyncio
from contextlib import ExitStack
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from simulated_qiwe import PNG, SimulatedQiWe, service


class QiWeDeliveryTests(SimulatedQiWe, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.target = str(uuid4())
        await self.start(stack, root, {self.target: {"namespace": "simulated-qiwe", "conversation_ref": "building-1"}})
        self.addAsyncCleanup(self.gateway.stop)

    async def deliver(self, content, validate=lambda: None):
        part = "text" if isinstance(content, str) else "image"
        raw = content.encode() if part == "text" else content.read_bytes()
        return await asyncio.wait_for(asyncio.to_thread(self.sender.deliver, self.target, part, content,
            str(uuid4()), service.sha(raw), validate), timeout=5)

    async def test_membership_requires_exact_account_and_room(self):
        verified = {"userId": "90071992547409931234", "name": "模拟小禾"}
        same_name = {"userId": "other", "name": "模拟小禾"}
        member = service.sha(verified["userId"].encode())
        for rooms in ([], [{"roomId": "other", "memberList": [verified]}],
                      [{"roomId": "building-1", "memberList": [same_name]}],
                      [{"roomId": "building-1", "memberList": [verified, verified]}]):
            self.rooms = rooms
            with self.assertRaisesRegex(service.ArrivalError, "current_target_membership_required"):
                await asyncio.to_thread(self.sender.member_observation, self.target, member)
        self.rooms = [{"roomId": "building-1", "memberList": [same_name, verified]}]
        observed = await asyncio.to_thread(self.sender.member_observation, self.target, member)
        self.assertTrue(observed.endswith("+00:00"))
        self.assertEqual(self.calls, [])

    async def test_original_twice_and_exact_text_use_pinned_group(self):
        text = "欢迎 小禾 来到社区。"
        for _ in range(2):
            self.assertEqual(await self.deliver(self.image), "simulated-message")
        self.assertEqual(await self.deliver(text), "simulated-message")
        self.assertEqual([c["method"] for c in self.calls], ["/msg/sendImage", "/msg/sendImage", "/msg/sendHyperText"])
        self.assertTrue(all(c["params"]["toId"] == "building-1" and c["params"]["guid"] == "simulated-device" for c in self.calls))
        self.assertEqual(self.calls[-1]["params"]["content"], [{"subtype": 0, "text": text}])
        self.assertEqual([data for data, _ in self.uploads], [PNG, PNG])
        self.assertNotEqual(self.uploads[0][1]["filename"], self.uploads[1][1]["filename"])
        self.assertFalse(self.adapter._chart_replies.awaiting_callback())

    async def test_revocation_during_upload_and_precommit_abort_never_send(self):
        with self.assertRaises(service.BeforeCommit):
            await self.deliver(self.image, lambda: (_ for _ in ()).throw(PermissionError()))
        def revoke():
            self.config["enabled"] = False
            self.save()
        self.after_upload = revoke
        with self.assertRaises(service.BeforeCommit):
            await self.deliver(self.image)
        self.assertEqual(len(self.uploads), 2)
        self.assertEqual(self.calls, [])

    async def test_wrong_profile_or_peer_blocks_even_before_upload(self):
        with patch.dict(os.environ, {"HERMES_HOME": str(self.root / "other")}):
            with self.assertRaises(service.BeforeCommit):
                await self.deliver(self.image)
        self.peer.return_value = self.uid + 2
        with self.assertRaises(service.BeforeCommit):
            await self.deliver(self.image)
        self.assertEqual((self.uploads, self.calls), ([], []))

    async def test_no_dry_run_no_altered_text_no_misrouted_receipt(self):
        self.adapter.qiwe.send_enabled = False
        with self.assertRaises(service.BeforeCommit):
            await self.deliver("欢迎")
        self.adapter.qiwe.send_enabled = True
        with self.assertRaises(service.BeforeCommit):
            await self.deliver("字" * (self.adapter.qiwe.max_reply_chars + 1))
        self.assertEqual(self.calls, [])
        invalid = [
            {"isSendSuccess": 1},
            {"isSendSuccess": 1, "msgUniqueIdentifier": "wrong", "toId": "other"},
            {"isSendSuccess": 1, "msgUniqueIdentifier": "wrong", "guid": "other"},
            {"isSendSuccess": True, "msgUniqueIdentifier": "bad"},
            {"isSendSuccess": 1, "msgUniqueIdentifier": "-2"},
            {"isSendSuccess": 1, "msgUniqueIdentifier": "字" * 81},
        ]
        for receipt in invalid:
            self.receipt = receipt
            with self.assertRaises((ValueError, ConnectionError)):
                await self.deliver("欢迎")
        self.assertEqual(len(self.calls), len(invalid))

        # Duplicate keys must not let the last value turn a rejected send
        # into a success. These replies arrive after the host commits.
        for content, raw in (
            ("欢迎", b'{"code":0,"data":[{"isSendSuccess":0,"isSendSuccess":1,"msgUniqueIdentifier":"bad"}]}'),
            (self.image, b'{"code":1,"code":0,"data":{"isSendSuccess":1,"msgUniqueIdentifier":"bad"}}'),
        ):
            self.receipt = raw
            with self.assertRaises((ValueError, ConnectionError)):
                await self.deliver(content)
        self.assertEqual(len(self.calls), len(invalid) + 2)
