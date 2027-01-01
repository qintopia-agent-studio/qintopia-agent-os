"""Exercise the real local socket with a simulated provider, never a network session."""
import asyncio
import json
from contextlib import ExitStack
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from simulated_qiwe import PNG, SimulatedQiWe, plugin, qiwe, service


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

    async def test_slow_media_steps_do_not_consume_each_others_budget(self):
        # Advance the loop clock at each host check and at the CDN
        # callback. The original 120 s deadline would expire before commit.
        loop = asyncio.get_running_loop()
        clock = loop.time
        elapsed = 0
        checks = []
        def verify():
            nonlocal elapsed
            checks.append(elapsed)
            elapsed += 40

        receiver = self.adapter._chart_replies
        callback = receiver.callback
        async def delayed(envelope):
            nonlocal elapsed
            elapsed += 43
            await callback(envelope)

        with (patch.object(loop, "time", lambda: clock() + elapsed),
              patch.object(loop, "slow_callback_duration", 200),
              patch.object(receiver, "callback", delayed)):
            receipt = await asyncio.to_thread(self.sender.deliver, self.target, "image", self.image,
                str(uuid4()), service.sha(PNG), verify)
        self.assertTrue(receipt)
        self.assertEqual(checks, [0, 40, 123])
        self.assertEqual((len(self.uploads), len(self.calls)), (1, 1))

    async def test_formal_check_after_cdn_can_span_multiple_valid_call_timeouts(self):
        await self.formal_after_cdn(10)

    async def test_final_check_can_outlast_one_pms_observation(self):
        await self.formal_after_cdn(22)

    async def test_member_expires_first_after_cdn(self):
        await self.formal_after_cdn(10, member_first=True)

    async def test_departure_before_member_refresh_stops_submission(self):
        await self.formal_after_cdn(22, stop="left")

    async def test_changed_approval_after_member_refresh_stops_submission(self):
        await self.formal_after_cdn(22, stop="approval")

    async def test_second_expiry_after_member_refresh_stops_submission(self):
        await self.formal_after_cdn(22, stop="expired")

    async def test_text_limit_shrinks_during_last_refresh(self):
        await self.formal_after_cdn(22, stop="budget")

    async def formal_after_cdn(self, context_seconds, member_first=False, stop=None):
        from test_arrival import CASE, Source, TOKEN, context

        loop = asyncio.get_running_loop()
        clock = loop.time
        source = Source()
        source.attachments = [service.sha(TOKEN.encode())]
        state = dict(context(card=True), target=self.target, conversation="building-1",
                     phase="formal", member={"hash": service.sha(b"synthetic-resident")})
        elapsed = 0
        observed = 0
        member_at = None
        active = False
        calls = []
        issued = {}

        def uploaded():
            nonlocal active
            active = True

        def delay(name, seconds):
            nonlocal elapsed, member_at, observed
            if active:
                if name == "members":
                    member_at = elapsed  # The outlet timestamps before querying the room.
                if member_first and "refresh" not in calls:
                    if name == "prepare_formal":
                        observed = elapsed  # A concurrent read updated PMS only.
                    if name in ("row", "attachments"):
                        seconds = 14
                calls.append(name)
                elapsed += seconds

        def step(operation, **data):
            nonlocal active, observed
            if operation == "refresh_route":
                return state
            if operation == "refresh":
                if active:
                    self.assertEqual(data["attempt"], issued["image"])
                    self.assertEqual(data["basis_hash"],state["basis_hash"])
                    delay("refresh", 5)
                    if stop == "left":
                        self.rooms = []
                    if stop == "budget":
                        self.adapter.qiwe.max_reply_chars = 2
                observed = elapsed
                return {"refreshed": True, "basis_hash": state["basis_hash"]}
            if operation == "finish":
                active = False
                state["parts"][data["part"]] = data["outcome"]
                return {"status": data["outcome"]}
            if operation == "begin":
                state["parts"][data["part"]] = "sending"
                issued[data["part"]] = str(uuid4())
                return {"status": "started", "attempt": issued[data["part"]]}
            delay(operation, context_seconds if operation == "context" else 10)
            if operation == "context":
                return state
            if operation == "prepare_formal":
                changed = stop == "approval" and "refresh" in calls
                return {"status": "ready", "proof_hash": ("2" if changed else "1")*64, "text": "欢迎 小禾"}
            self.assertEqual(operation, "verify_formal")
            if stop == "expired" and "refresh" in calls:
                raise service.ArrivalError("member_refresh_required")
            if elapsed - observed > 60:
                raise service.ArrivalError("pms_refresh_required")
            if active and elapsed - member_at > 60:
                raise service.ArrivalError("member_refresh_required")
            return {"verified": True}

        def timed(name, seconds, fn):
            def wrapped(*args, **kwargs):
                result = fn(*args, **kwargs)
                delay(name, seconds)
                return result
            return wrapped

        self.after_upload = uploaded
        source.arrival_attachments = timed("attachments", 4, source.arrival_attachments)
        source.arrival_material = timed("row", 4, source.arrival_material)
        self.sender.member_observation = timed("members", 14, self.sender.member_observation)
        grant = Mock(return_value="erhua")
        grant.operator_route.return_value = None
        worker = service.ArrivalService(Mock(step=step), source, self.sender, self.root, refresh_stale=True)
        with (patch.object(loop, "time", lambda: clock() + elapsed),
              patch.object(loop, "slow_callback_duration", 200)):
            if stop:
                with self.assertRaisesRegex(service.ArrivalError, "channel_not_committed"):
                    await asyncio.to_thread(worker.process, CASE, grant)
                self.assertEqual(calls.count("refresh"), 1)
                self.assertEqual((len(self.uploads), len(self.calls)), (1, 0))
                self.assertEqual(state["parts"], {"image": "not_sent"})
                return
            result = await asyncio.to_thread(worker.process, CASE, grant)
        checks = ["context", "members", "prepare_formal", "attachments", "row", "verify_formal"]
        if context_seconds == 22 or member_first:
            checks += ["refresh", "members", "prepare_formal", "attachments", "row", "verify_formal"]
        self.assertEqual(calls, checks)
        expected = 119 if member_first else (111 if context_seconds == 22 else 52)
        self.assertEqual((elapsed, result["status"]), (expected, "complete"))
        self.assertEqual((len(self.uploads), len(self.calls)), (1, 2))

    async def test_membership_requires_exact_account_and_room(self):
        verified = {"userId": "90071992547409931234", "name": "模拟小禾"}
        same_name = {"userId": "other", "name": "模拟小禾"}
        member = service.sha(verified["userId"].encode())
        for rooms in ([], [{"roomId": "other", "memberList": [verified]}],
                      [{"roomId": "building-1", "chatId": "other", "memberList": [verified]}],
                      [{"room_id": "building-1", "id": "other", "memberList": [verified]}],
                      [{"memberList": [verified]}],
                      [{"roomId": "building-1", "memberList": [same_name]}],
                      [{"roomId": "building-1", "memberList": [verified, verified]}]):
            self.rooms = rooms
            with self.assertRaisesRegex(service.ArrivalError, "current_target_membership_required"):
                await asyncio.to_thread(self.sender.member_observation, self.target, member)
        self.rooms = [{"roomId": "building-1", "chatId": "building-1", "memberList": [same_name, verified]}]
        observed = await asyncio.to_thread(self.sender.member_observation, self.target, member)
        self.assertTrue(observed.endswith("+00:00"))
        self.assertEqual(self.calls, [])

    async def test_room_detail_has_its_own_limit_without_enlarging_send_receipts(self):
        # A normal single-room roster can be larger than a send response.
        roster = [{"userId": str(n), "name": "模拟同学" * 10} for n in range(480)]
        resident = {"userId": "simulated-new-resident"}
        roster.append(resident)
        member = service.sha(resident["userId"].encode())
        self.rooms = [{"roomId": "building-1", "memberList": roster}]
        self.assertGreater(len(json.dumps(self.rooms, ensure_ascii=False).encode()), 65536)
        self.assertLess(len(json.dumps(self.rooms).encode()), 1024 * 1024)
        observed = await asyncio.to_thread(self.sender.member_observation, self.target, member)
        self.assertTrue(observed.endswith("+00:00"))
        roster.append(resident)
        with self.assertRaisesRegex(service.ArrivalError, "current_target_membership_required"):
            await asyncio.to_thread(self.sender.member_observation, self.target, member)
        roster.pop()
        for n in range(12):
            roster[n]["extra"] = "x" * 100000
        with self.assertRaisesRegex(service.ArrivalError, "current_target_membership_required"):
            await asyncio.to_thread(self.sender.member_observation, self.target, member)
        self.assertFalse(self.calls)
        self.receipt = {"isSendSuccess": 1, "msgUniqueIdentifier": "simulated-large", "extra": "x" * 65536}
        for content in ("欢迎", self.image):
            with self.assertRaises((ValueError, ConnectionError)):
                await self.deliver(content)
        self.assertEqual(len(self.calls), 2)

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

    async def test_revoke_route_while_receiving_image_prevents_upload(self):
        header = {"target": self.target, "namespace": "simulated-qiwe", "chat": "building-1",
                  "part": "image", "size": len(PNG), "attempt": str(uuid4()), "digest": service.sha(PNG),
                  "media_checks": True, "paired_size": 0, "paired_digest": service.sha(b"")}
        self.after_upload = Mock()
        checked = asyncio.Event()
        check = self.gateway.check

        def observe():
            routes = check()
            checked.set()
            return routes

        # Force revocation between the header check and receipt of the last byte.
        for changes in ({"enabled": False}, {"targets": {str(uuid4()): self.targets[self.target]}},
                        {"targets": {self.target: {"namespace": "simulated-qiwe", "conversation_ref": "building-2"}}}):
            with self.subTest(changes=changes), patch.object(self.gateway, "check", observe):
                self.save()
                self.uploads.clear()
                self.after_upload.reset_mock()
                checked.clear()
                reader, writer = await asyncio.open_unix_connection(self.path)
                try:
                    writer.write(json.dumps(header).encode() + b"\n" + PNG[:-1])
                    await writer.drain()
                    await asyncio.wait_for(checked.wait(), 2)
                    with patch.dict(self.config, changes):
                        self.save()
                    writer.write(PNG[-1:])
                    await writer.drain()
                    self.assertEqual(await asyncio.wait_for(reader.read(1), 2), b"")
                    self.assertEqual((len(self.uploads), self.after_upload.call_count, len(self.calls)), (0, 0, 0))
                finally:
                    writer.close()
                    await writer.wait_closed()

    async def test_image_requires_bound_caption_before_any_upload(self):
        raw = "预计入住".encode()
        header = {"target": self.target, "namespace": "simulated-qiwe", "chat": "building-1",
                  "part": "image", "size": len(PNG), "attempt": str(uuid4()), "digest": service.sha(PNG),
                  "media_checks": True}
        for invalid in ({}, {"paired_size": len(raw), "paired_digest": service.sha(b"other")},
                        {"paired_size": 32769, "paired_digest": service.sha(raw)}):
            reader, writer = await asyncio.open_unix_connection(self.path)
            try:
                writer.write(json.dumps({**header, **invalid}).encode() + b"\n" + PNG + raw)
                await writer.drain()
                self.assertEqual(await asyncio.wait_for(reader.read(1), 2), b"")
            finally:
                writer.close()
                await writer.wait_closed()
        self.assertEqual((self.uploads, self.calls), ([], []))

    async def test_image_permission_cannot_skip_a_step_or_commit_a_message(self):
        attempt = str(uuid4())
        header = {"target": self.target, "namespace": "simulated-qiwe", "chat": "building-1",
                  "part": "image", "size": len(PNG), "attempt": attempt, "digest": service.sha(PNG)}
        for replies, expected in (([], (0, 0)), (["commit"], (0, 0)), (["stage", "stage"], (1, 0)),
                                  (["stage", "cdn", "cdn"], (1, 1))):
            with self.subTest(replies=replies):
                self.uploads.clear()
                self.after_upload = Mock()
                reader, writer = await asyncio.open_unix_connection(self.path)
                try:
                    # A legacy request lacks the handshake marker altogether.
                    request = (dict(header, media_checks=True, paired_size=0, paired_digest=service.sha(b""))
                               if replies else header)
                    writer.write(json.dumps(request).encode() + b"\n" + PNG)
                    await writer.drain()
                    for step in replies:
                        self.assertTrue(await asyncio.wait_for(reader.readline(), 2))
                        writer.write(json.dumps({step: attempt}).encode() + b"\n")
                        await writer.drain()
                    self.assertEqual(await asyncio.wait_for(reader.read(1), 2), b"")
                    self.assertEqual((len(self.uploads), self.after_upload.call_count), expected)
                    self.assertFalse(self.calls)
                    self.assertFalse(self.adapter._chart_replies.awaiting_callback())
                finally:
                    writer.close()
                    await writer.wait_closed()

    async def test_busy_callback_does_not_queue_permission_or_block_other_images(self):
        registered = self.adapter._chart_replies.registration
        staged = asyncio.Event()
        self.after_stage = staged.set
        self.after_upload = Mock()
        async with registered:
            with self.assertRaises(service.BeforeCommit):
                await self.deliver(self.image)
        self.assertTrue(staged.is_set())
        self.assertEqual((len(self.uploads), self.after_upload.call_count, self.calls), (1, 0, []))

        def verify():
            self.assertFalse(registered.locked())

        self.assertEqual(await self.deliver(self.image, verify), "simulated-message")
        self.assertEqual((self.after_upload.call_count, len(self.calls)), (1, 1))

    async def test_released_registration_with_an_earlier_waiter_cannot_queue_cdn_grant(self):
        charts = self.adapter._chart_replies
        lock = charts.registration
        waiting, withdrawn = asyncio.Event(), asyncio.Event()
        self.after_upload = Mock()
        upload = charts.upload_for_delivery

        async def earlier_upload():
            waiting.set()
            async with lock:
                withdrawn.set()

        async def handoff(*args, authorize_media, **kwargs):
            async def grant(step):
                await authorize_media(step)
                if step == "cdn":
                    # The first waiter was woken but has not yet resumed.
                    lock.release()
            return await upload(*args, authorize_media=grant, **kwargs)

        def validate():
            if withdrawn.is_set():
                raise PermissionError("consent_revoked")

        await lock.acquire()
        other = asyncio.create_task(earlier_upload())
        await waiting.wait()
        with patch.object(charts, "upload_for_delivery", handoff), self.assertRaises(service.BeforeCommit):
            await self.deliver(self.image, validate)
        await asyncio.wait_for(other, 2)
        self.assertTrue(withdrawn.is_set())
        self.assertEqual((len(self.uploads), self.after_upload.call_count, self.calls), (1, 0, []))
        self.assertFalse(charts.awaiting_callback())
        # A fresh authorization can still upload and receive its own callback.
        self.assertEqual(await self.deliver(self.image), "simulated-message")

    async def test_revocation_during_upload_and_precommit_abort_never_send(self):
        with self.assertRaises(service.BeforeCommit):
            await self.deliver(self.image, lambda: (_ for _ in ()).throw(PermissionError()))
        self.assertEqual((self.uploads, self.calls), ([], []))
        def revoke():
            self.config["enabled"] = False
            self.save()
        self.after_upload = revoke
        with self.assertRaises(service.BeforeCommit):
            await self.deliver(self.image)
        self.assertEqual(len(self.uploads), 1)
        self.assertEqual(self.calls, [])

        # Revocation while the temporary file is being read back must stop CDN submission.
        self.config["enabled"] = True
        self.save()
        self.after_stage = revoke
        self.after_upload = Mock()
        with self.assertRaises(service.BeforeCommit):
            await self.deliver(self.image)
        self.assertEqual((len(self.uploads), self.after_upload.call_count, len(self.calls)), (2, 0, 0))

        # Also exercise a revocation after readback, as the CDN registration lock is released.
        self.config["enabled"] = True
        self.save()
        lock = self.adapter._chart_replies.registration
        await lock.acquire()
        def release_revoked():
            revoke()
            lock.release()
        self.after_stage = lambda: asyncio.get_running_loop().call_soon(release_revoked)
        with self.assertRaises(service.BeforeCommit):
            await self.deliver(self.image)
        self.assertFalse(lock.locked())
        self.assertEqual((len(self.uploads), self.after_upload.call_count, len(self.calls)), (3, 0, 0))
        self.assertFalse(self.adapter._chart_replies.awaiting_callback())

    async def test_reconnect_after_abrupt_exit_preserves_live_or_non_socket_paths(self):
        path = Path(self.path)
        # A second owner must not detach an active listener.
        async def restart():
            return await plugin.ArrivalGateway.connect(self.adapter, self.file)

        with self.assertRaises(OSError):
            await restart()
        self.assertEqual(await self.deliver("原通道仍然可用"), "simulated-message")
        await self.gateway.stop()
        path.write_text("unrelated")
        with self.assertRaises(OSError):
            await restart()
        self.assertEqual(path.read_text(), "unrelated")
        path.unlink()
        # Exit with a listening socket, skipping all shutdown handlers.
        await asyncio.to_thread(subprocess.run, [sys.executable, "-c",
            "import socket,sys,os; s=socket.socket(socket.AF_UNIX); s.bind(sys.argv[1]); s.listen(); os._exit(0)",
            self.path], check=True, timeout=5)
        self.assertTrue(path.is_socket())
        replacement = await restart()
        self.addAsyncCleanup(replacement.stop)
        await self.gateway.stop()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(await self.deliver("恢复后新请求"), "simulated-message")
        self.assertEqual(len(self.calls), 2)

    async def test_final_member_or_approval_check_cannot_outlive_consent_or_attachment(self):
        from test_arrival import Source, context, TOKEN, CASE

        for part, change, stage in (("image", "withdraw", "member"), ("text", "remove", "member"),
                                    ("image", "remove", "approval"), ("text", "withdraw", "approval"),
                                    ("text", "withdraw", "attachment"), ("image", "remove", "attachment"),
                                    ("text", "replace", "attachment"), ("image", "revoke", "row"),
                                    ("text", "revoke", "row"), ("image", "limit", "upload"),
                                    ("image", "withdraw", "staged"), ("image", "revoke", "staged"),
                                    ("image", "remove", "staged"), ("image", "withdraw", "before_stage")):
            with self.subTest(part=part, stage=stage, change=change):
                self.calls.clear()
                self.uploads.clear()
                self.adapter.qiwe.max_reply_chars = 128
                source = Source()
                source.attachments = [service.sha(TOKEN.encode())]
                prior = {} if part == "image" else {"image": "sent"}
                state = dict(context(prior, card=True), target=self.target, conversation="building-1",
                             phase="formal", member={"hash": service.sha(b"synthetic-resident")})
                outcomes = []
                attempt = str(uuid4())

                def change_source():
                    if ready.is_set():
                        if change == "withdraw":
                            source.consent = False
                        elif change == "remove":
                            source.attachments = []
                        elif change == "replace":
                            source.attachments = [service.sha(b"replacement")]
                        changed.set()

                def read_attachments(record):
                    snapshot = list(source.attachments)
                    if stage == "attachment":
                        change_source()
                    return "模拟原卡列", snapshot

                material = source.arrival_material

                def read_row(record, *, formal, card_name):
                    value = material(record, formal=formal, card_name=card_name)
                    if stage == "row":
                        change_source()
                    return value

                source.arrival_attachments = read_attachments
                source.arrival_material = read_row

                def step(operation, **data):
                    if operation == "context":
                        return state
                    if operation == "prepare_formal":
                        if stage == "approval":
                            change_source()
                        return {"status": "ready", "proof_hash": "1"*64, "text": "欢迎 小禾"}
                    if operation == "verify_formal":
                        self.assertEqual((data["attempt"], data["part"]), (attempt, part))
                        self.assertEqual(data["proof_hash"], "1"*64)
                        if change == "revoke" and changed.is_set():
                            raise service.ArrivalError("source_changed")
                        return {"verified": True}
                    if operation == "begin":
                        state["parts"] = {**prior, part: "sending"}
                        return {"status": "started", "attempt": attempt}
                    self.assertEqual(operation, "finish")
                    self.assertEqual((data["attempt"], data["part"]), (attempt, part))
                    outcomes.append(data["outcome"])
                    state["parts"][part] = data["outcome"]

                grant = Mock(return_value="erhua")
                grant.operator_route.return_value = None
                worker = service.ArrivalService(Mock(step=step), source, self.sender, self.root)
                ready = asyncio.Event()
                changed = asyncio.Event()
                send = self.adapter.send_resident_arrival
                present = self.adapter.arrival_member_present

                def staged():
                    if stage == "staged":
                        ready.set()
                        change_source()

                def submitted():
                    ready.set()
                    if stage == "upload":
                        self.adapter.qiwe.max_reply_chars = 2
                        changed.set()

                self.after_stage = staged
                self.after_upload = Mock(side_effect=submitted)

                async def sending(*args):
                    if part == "text" or stage == "before_stage":
                        ready.set()
                    if stage == "before_stage":
                        change_source()
                    return await send(*args)

                async def checking(*args):
                    verified = await present(*args)
                    if stage == "member":
                        change_source()
                    return verified

                with patch.object(self.adapter, "send_resident_arrival", sending), \
                        patch.object(self.adapter, "arrival_member_present", checking):
                    failure = None
                    try:
                        await asyncio.wait_for(asyncio.to_thread(worker.process, CASE, grant), timeout=5)
                    except service.ArrivalError as error:
                        failure = error.code
                self.assertTrue(changed.is_set())
                self.assertEqual([c["method"] for c in self.calls], [])
                self.assertEqual(outcomes, ["not_sent"])
                self.assertEqual(failure, "channel_not_committed")
                self.assertEqual(len(self.uploads), int(part == "image" and stage != "before_stage"))
                self.assertEqual(self.after_upload.call_count,
                                 int(part == "image" and stage not in ("before_stage", "staged")))
                self.assertFalse(self.adapter._chart_replies.awaiting_callback())

    async def test_preview_withdrawal_after_staging_does_not_reach_cdn(self):
        from test_arrival import CASE, Source, TOKEN, context

        source = Source()
        source.attachments = [service.sha(TOKEN.encode())]
        state = dict(context({"text": "sent"}, card=True), phase="preview", target=self.target,
                     conversation="building-1")
        attempt = str(uuid4())
        outcomes = []

        def step(operation, **data):
            if operation == "context":
                return state
            if operation == "begin":
                self.assertEqual(data["part"], "image")
                state["parts"]["image"] = "sending"
                return {"status": "started", "attempt": attempt}
            self.assertEqual(operation, "finish")
            outcomes.append((data["part"], data["attempt"], data["outcome"]))

        grant = Mock(return_value="erhua")
        grant.operator_route.return_value = None
        worker = service.ArrivalService(Mock(step=step), source, self.sender, self.root)
        self.after_stage = lambda: setattr(source, "consent", False)
        self.after_upload = Mock()
        with self.assertRaisesRegex(service.ArrivalError, "channel_not_committed"):
            await asyncio.wait_for(asyncio.to_thread(worker.process, CASE, grant), timeout=5)
        self.assertFalse(source.consent)
        self.assertEqual(outcomes, [("image", attempt, "not_sent")])
        self.assertEqual((len(self.uploads), self.after_upload.call_count, self.calls, self.queries), (1, 0, [], []))

    async def test_pair_requires_lossless_text_before_first_claim(self):
        from test_arrival import CASE, Source, TOKEN, context

        self.adapter.qiwe.max_reply_chars = 24
        for phase, text in (("preview", None), ("formal", "欢" * 25),
                            ("formal", " 欢迎小禾"), ("formal", "欢迎\r\n小禾")):
            with self.subTest(phase=phase, text=text):
                source = Source()
                source.attachments = [service.sha(TOKEN.encode())]
                state = dict(context({}, card=True), target=self.target, conversation="building-1",
                             phase=phase, member={"hash": service.sha(b"synthetic-resident")})
                def step(operation, **data):
                    if operation == "context":
                        return state
                    if operation == "prepare_formal" and phase == "formal":
                        return {"status": "ready", "proof_hash": "1"*64, "text": text}
                    self.fail(f"unexpected ledger action {operation}")
                grant = Mock(return_value="erhua")
                grant.operator_route.return_value = None
                worker = service.ArrivalService(Mock(step=step), source, self.sender, self.root)
                with self.assertRaisesRegex(service.ArrivalError, "channel_not_committed"):
                    await asyncio.wait_for(asyncio.to_thread(worker.process, CASE, grant), timeout=5)
                self.assertEqual((self.uploads, self.calls), ([], []))

        # Exactly at the account's character limit is allowed, including
        # multibyte text. Checking alone must not invoke the provider.
        exact = "欢" * 24
        await asyncio.to_thread(self.sender.check_text, self.target, exact)
        self.assertEqual((self.uploads, self.calls), ([], []))
        self.assertEqual(await self.deliver(exact), "simulated-message")
        self.assertEqual(self.calls[0]["params"]["content"], [{"subtype": 0, "text": exact}])

    async def test_text_limit_shrinks_during_commit_authorization(self):
        def reduce_limit():
            self.adapter.qiwe.max_reply_chars = 2
        with self.assertRaises(service.BeforeCommit):
            await self.deliver("欢迎小禾入住", reduce_limit)
        self.assertEqual(self.adapter.qiwe.max_reply_chars, 2)
        self.assertEqual(self.calls, [])

    def prepare_disconnect(self):
        adapter = self.adapter
        adapter._arrival_gateway = self.gateway
        adapter._comfort_tool = adapter._chart_tool = None
        adapter._reminder_worker = AsyncMock()
        adapter._space_agent_completion = AsyncMock()
        adapter._dispatch_tasks = set()
        runner = adapter._runner = AsyncMock()
        adapter._mark_disconnected = Mock()
        return runner

    async def test_disconnect_closes_stalled_commit_and_preserves_uncertain_post(self):
        from test_arrival import CASE, Source, context

        runner = self.prepare_disconnect()
        reader, writer = await asyncio.open_unix_connection(self.path)
        self.addCleanup(writer.close)
        attempt = str(uuid4())
        request = {"target": self.target, "namespace": "simulated-qiwe", "chat": "building-1",
                   "part": "image", "size": len(PNG), "digest": service.sha(PNG), "attempt": attempt,
                   "media_checks": True, "paired_size": 0, "paired_digest": service.sha(b"")}
        writer.write(json.dumps(request).encode() + b"\n" + PNG)
        for step in ("stage", "cdn", "commit"):
            ready = json.loads(await asyncio.wait_for(reader.readline(), 2))
            self.assertEqual(ready.get("media", "commit"), step)
            if step != "commit":
                writer.write(json.dumps({step: attempt}).encode() + b"\n")
        # Hold the image commit open. The concurrent text post has been
        # submitted, but its receipt is still unavailable at shutdown.
        state = dict(context(card=False), target=self.target, conversation="building-1", phase="preview")
        outcomes = []
        def ledger(operation, **data):
            if operation == "context":
                return state
            if operation == "begin":
                state["parts"]["text"] = "sending"
                return {"status": "started", "attempt": str(uuid4())}
            self.assertEqual(operation, "finish")
            outcomes.append(data["outcome"])
            state["parts"]["text"] = data["outcome"]
            return {"status": data["outcome"]}
        grant = Mock(return_value="erhua")
        grant.operator_route.return_value = None
        worker = service.ArrivalService(Mock(step=ledger), Source(), self.sender, self.root)
        submitted, release = asyncio.Event(), asyncio.Event()
        post = self.adapter._submit_text
        async def delayed_reply(*args, **kwargs):
            result = await post(*args, **kwargs)
            submitted.set()
            await release.wait()
            return result
        with patch.object(self.adapter, "_submit_text", delayed_reply):
            active = asyncio.create_task(asyncio.to_thread(worker.process, CASE, grant))
            try:
                await asyncio.wait_for(submitted.wait(), 2)
                await asyncio.wait_for(self.adapter.disconnect(), 2)
                self.assertEqual(await asyncio.wait_for(reader.read(1), 1), b"")
                runner.cleanup.assert_awaited_once()
                self.adapter._mark_disconnected.assert_called_once()
                self.assertEqual((await asyncio.wait_for(active, 2))["status"], "unknown")
                self.assertEqual(outcomes, ["unknown"])
                self.assertEqual([c["method"] for c in self.calls], ["/msg/sendHyperText"])
            finally:
                release.set()
                writer.close()
                await asyncio.gather(active, return_exceptions=True)

    async def test_gateway_cleanup_failure_does_not_abort_disconnect(self):
        adapter = self.adapter
        runner = self.prepare_disconnect()
        with (patch.object(plugin.access, "remove_listener", side_effect=PermissionError("unsafe directory")),
              self.assertLogs("adapter", level="ERROR")):
            await adapter.disconnect()
        self.assertIsNone(adapter._arrival_gateway)
        self.assertFalse(self.gateway.active)
        adapter._reminder_worker.stop.assert_awaited_once()
        adapter._space_agent_completion.stop.assert_awaited_once()
        runner.cleanup.assert_awaited_once()
        adapter._mark_disconnected.assert_called_once()

    async def test_text_rejected_before_post_is_retryable_but_an_unknown_post_is_not(self):
        await self.reject_at_final_check("text", "limit")

    async def test_image_submission_checks_pending_caption_after_final_ledger_read(self):
        await self.reject_at_final_check("image", "limit")

    async def test_image_route_revoked_during_final_ledger_read(self):
        await self.reject_at_final_check("image", "route")

    async def test_text_route_revoked_during_final_ledger_read(self):
        await self.reject_at_final_check("text", "route")

    async def reject_at_final_check(self, rejected, change):
        from test_arrival import CASE, Source, TOKEN, context
        source = Source()
        source.attachments = [service.sha(TOKEN.encode())]
        state = dict(context(card=True), target=self.target, conversation="building-1",
                     phase="formal", member={"hash": service.sha(b"synthetic-resident")})
        claims, outcomes = [], []
        if rejected == "text" and change == "route":
            state["parts"] = {"image": "sent"}
        self.after_upload = Mock()
        active = None
        original_send = self.adapter.send_resident_arrival
        async def send(*args):
            nonlocal active
            active = args[1]
            if isinstance(self.receipt["msgUniqueIdentifier"], str):
                self.receipt["msgUniqueIdentifier"] = "message-" + args[3]
            return await original_send(*args)
        self.adapter.send_resident_arrival = send
        def step(operation, **data):
            if operation == "context":
                return state
            if operation == "prepare_formal":
                return {"status": "ready", "proof_hash": "1"*64, "text": "欢迎 小禾"}
            if operation == "verify_formal":
                # Only mutate after the outlet has requested its final commit.
                if (data["part"] == active == rejected and "not_sent" not in outcomes
                        and (active == "text" or self.after_upload.called)):
                    if change == "route":
                        with patch.dict(self.config, targets={str(uuid4()): self.targets[self.target]}):
                            self.save()
                    else:
                        self.adapter.qiwe.max_reply_chars = 2
                return {"verified": True}
            if operation == "begin":
                attempt = str(uuid4())
                claims.append((data["part"], attempt))
                state["parts"][data["part"]] = "sending"
                return {"status": "started", "attempt": attempt}
            self.assertEqual(operation, "finish")
            self.assertEqual(claims[-1], (data["part"], data["attempt"]))
            outcomes.append(data["outcome"])
            state["parts"][data["part"]] = data["outcome"]
            return {"status": data["outcome"]}
        grant = Mock(return_value="erhua")
        grant.operator_route.return_value = None
        worker = service.ArrivalService(Mock(step=step), source, self.sender, self.root)
        async def run():
            return await asyncio.to_thread(worker.process, CASE, grant)
        with self.assertRaisesRegex(service.ArrivalError, "channel_not_committed"):
            await run()
        prior = int(rejected == "text" and change == "limit")
        self.assertEqual(outcomes, ["sent"] * prior + ["not_sent"])
        self.assertEqual((len(self.uploads), len(self.calls)), (prior + int(rejected == "image"), prior))
        self.assertEqual(claims[-1][0], rejected)
        self.save()
        self.adapter.qiwe.max_reply_chars = 100
        self.assertEqual((await run())["status"], "complete")
        retry = ["image", "text"] if rejected == "image" else ["text"]
        self.assertEqual([part for part, _ in claims], ["image"] * prior + [rejected] + retry)
        self.assertEqual(outcomes, ["sent"] * prior + ["not_sent"] + ["sent"] * len(retry))
        self.assertEqual(len(self.calls), prior + len(retry))
        self.assertEqual(len(self.uploads), prior + 2 * int(rejected == "image"))
        # A provider response cannot stand in for the outlet's pre-send rejection.
        state["parts"] = {"image":"sent"} if rejected == "text" else {}
        self.receipt["msgUniqueIdentifier"] = {"not_sent": "provider-data"}
        self.assertEqual((await run())["status"], "unknown")
        self.assertEqual((await run())["status"], "unknown")
        self.assertEqual(outcomes[-1], "unknown")
        self.assertEqual(len(self.calls), prior + len(retry) + 1)

    async def test_wrong_profile_or_peer_blocks_even_before_upload(self):
        with patch.dict(os.environ, {"HERMES_HOME": str(self.root / "other")}):
            with self.assertRaises(service.BeforeCommit):
                await self.deliver(self.image)
        self.peer.return_value = self.uid + 2
        with self.assertRaisesRegex(service.ArrivalError, "channel_not_committed"):
            await asyncio.to_thread(self.sender.check_text, self.target, "欢迎")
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
