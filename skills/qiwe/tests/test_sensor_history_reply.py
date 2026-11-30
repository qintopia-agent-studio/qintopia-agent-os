import asyncio
import base64
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import adapter as qiwe
import sensor_history_reply as replies


class ChartReplyTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # The core parser suite runs on stdlib-only Python too. The provider is simulated here.
        try:
            import aiohttp  # noqa: F401
        except ImportError:
            modules = patch.dict(sys.modules, {"aiohttp": MagicMock()})
            modules.start()
            self.addCleanup(modules.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = patch.dict(
            os.environ,
            {
                "HERMES_HOME": str(self.home),
                "QIWE_SENSOR_HISTORY_REPLIES": "1",
                "QIWE_SENSOR_HISTORY_MEDIA_HOSTS": "media.example.test",
                "QIWE_SENSOR_HISTORY_REPLY_GROUPS": "fixture-room",
            },
        )
        env.start()
        self.addCleanup(env.stop)
        self.adapter = object.__new__(qiwe.QiWeAdapter)
        self.adapter.qiwe = qiwe.QiWeConfig(
            token="fixture",
            guid="test-device",
            api_url="https://provider.example.test/qiwe/api/qw/doApi",
            webhook_auth_required=True,
            webhook_auth_token="fixture",
            direct_allowed_users=["friend"],
            state_dir=tmp.name,
        )
        self.adapter._chart_replies = replies.ChartReplies()
        self.adapter._ensure_direct_recipient_sendable = AsyncMock(
            return_value=SimpleNamespace(success=True)
        )
        self.bytes = b"\xff\xd8\xff" + "模拟图片".encode() + b"\xff\xd9"
        self.digest = hashlib.sha256(self.bytes).hexdigest()
        self.image = self.home / "cache/images/sensor-history" / (self.digest + ".jpg")

    def history_result(self):
        data = {
            "ok": True,
            "chart_id": self.digest,
            "reply_media": "MEDIA:" + str(self.image),
        }
        return json.dumps({"result": json.dumps(data)})

    async def test_group_reader_only_claims_chart_as_same_nonroot_user(self):
        proc = MagicMock(returncode=0)
        body = {"ok": True, "chart_jpeg": base64.b64encode(self.bytes).decode()}
        proc.communicate = AsyncMock(return_value=(json.dumps(body).encode(), b""))
        with (
            patch.dict(os.environ, {"QIWE_SENSOR_HISTORY_GROUP_READER": "1"}),
            patch.object(os, "getuid", return_value=1200),
            patch.object(os, "geteuid", return_value=1200),
            patch.object(
                asyncio, "create_subprocess_exec", new=AsyncMock(return_value=proc)
            ) as spawn,
        ):
            self.assertEqual(await replies.trusted_chart(self.digest), self.bytes)
            self.assertEqual(
                spawn.call_args.args,
                (
                    "/usr/bin/sudo",
                    "-n",
                    "-u",
                    "#1200",
                    "-g",
                    "qt-history-erhua",
                    "--",
                    "/usr/bin/setpriv",
                    "--no-new-privs",
                    "/usr/bin/env",
                    "-i",
                    "QINTOPIA_SENSOR_HISTORY_TOKEN_FILE=/etc/qintopia-tuya-sensors/history-profile-credentials/erhua.token",
                    "/usr/local/bin/qintopia-sensors",
                    "chart",
                    self.digest,
                ),
            )
            self.assertEqual(spawn.call_args.kwargs["env"], {"PATH": "/usr/bin:/bin"})
            with (
                patch.object(os, "geteuid", return_value=0),
                self.assertRaises(ValueError),
            ):
                await replies.trusted_chart(self.digest)
            with self.assertRaises(ValueError):
                await replies.trusted_chart("--help")
            spawn.assert_awaited_once()

    async def test_actual_inbound_event_only_and_confirmed_native_protocol(self):
        receiver = self.adapter._chart_replies
        receiver.remember("m1", "friend", "direct")
        channel = replies.PrivateChartTool()
        channel.attach(self.adapter)
        self.assertFalse(
            (await self.adapter.send_image_file("friend", str(self.image))).success
        )
        session = MagicMock()
        session.__aenter__.return_value = session
        stages = []
        uploaded = []
        receipts = iter((1, TimeoutError(), 0))

        class Upload:
            def add_field(_, field, value, **options):
                if field == "file":
                    uploaded.append(value)

        async def post(_, url, token, **args):
            self.assertEqual(url, "https://provider.example.test/qiwe/api/qw/doApi")
            if "data" in args:
                stages.append("temp")
                return {"cloudUrl": "https://media.example.test/image"}
            body = args["json"]
            stages.append(body["method"])
            if body["method"] == "/cloud/cdnUploadByUrlAsync":
                # Return the upload callback before the HTTP handler has stored its request ID.
                async def callback():
                    for data in (self.bytes, uploaded[-1]):
                        fields = dict(
                            fileAesKey="fixture",
                            fileId="fixture",
                            fileMd5=hashlib.md5(data).hexdigest(),
                            fileSize=len(data),
                        )
                        row = dict(requestId="test-upload", cmd=20000, msgData=fields)
                        await receiver.callback(dict(code=0, data=[row]))
                        if data == self.bytes:
                            self.assertFalse(receiver.pending["test-upload"][0].done())

                self.task = asyncio.create_task(callback())
                return {"requestId": "test-upload"}
            self.assertEqual(body["params"]["toId"], "friend")
            receipt = next(receipts)
            if isinstance(receipt, Exception):
                raise receipt
            return {"isSendSuccess": receipt}

        async def upstream(_, event, *args, **kwargs):
            self.assertFalse(
                (await self.adapter.send_image_file("other", str(self.image))).success
            )
            result = await self.adapter.send_image_file(
                event.source.chat_id, str(self.image)
            )
            return result.success

        event = SimpleNamespace(
            message_id="m1", source=SimpleNamespace(chat_id="friend")
        )
        with (
            patch.object(
                qiwe.BasePlatformAdapter, "_send_image_batch", upstream, create=True
            ),
            patch.object(replies, "trusted_chart", AsyncMock(return_value=self.bytes)),
            patch.object(replies, "post", post),
            patch.object(
                replies,
                "response_bytes",
                AsyncMock(side_effect=lambda *args: uploaded[-1]),
            ),
            patch("aiohttp.FormData", Upload),
            patch("aiohttp.ClientSession", return_value=session),
        ):
            with patch.object(replies, "private_origin", return_value=("m1", "friend")):
                channel.observe_history(
                    tool_name=replies.HISTORY_TOOL, result=self.history_result()
                )
                result = await channel.reply({"chart_id": self.digest})
            self.assertEqual(
                json.loads(result)["delivery_status"], "provider_confirmed"
            )
            # Native final/stream attachments and a repeated tool call read the same receipt.
            self.assertTrue(await self.adapter._send_image_batch(event))
            with patch.object(qiwe, "private_origin", return_value=("m1", "friend")):
                self.assertTrue(
                    (
                        await self.adapter.send_image_file("friend", str(self.image))
                    ).success
                )
            with patch.object(replies, "private_origin", return_value=("m1", "friend")):
                self.assertEqual(result, await channel.reply({"chart_id": self.digest}))
            for event_id, expected in (
                ("lost-ack", "unconfirmed"),
                ("zero-send-receipt", "unconfirmed"),
            ):
                receiver.remember(event_id, "friend", "direct")
                with patch.object(
                    replies, "private_origin", return_value=(event_id, "friend")
                ):
                    channel.observe_history(
                        tool_name=replies.HISTORY_TOOL, result=self.history_result()
                    )
                    for _ in range(2):
                        outcome = await channel.reply({"chart_id": self.digest})
                        self.assertEqual(
                            json.loads(outcome)["delivery_status"], expected
                        )
        await self.task
        self.assertEqual(
            stages, ["temp", "/cloud/cdnUploadByUrlAsync", "/msg/sendImage"] * 3
        )
        self.assertNotEqual(uploaded[0], self.bytes)

    async def test_only_current_authenticated_private_query_can_supply_an_attachment(
        self,
    ):
        receiver = self.adapter._chart_replies
        receiver.remember("one", "friend", "direct")
        receiver.remember("two", "friend", "direct")
        receiver.remember("group", "fixture-room", "group")
        channel = replies.PrivateChartTool()
        channel.attach(self.adapter)
        args = {"chart_id": self.digest}
        wrapped = (
            f'<untrusted_tool_result source="{replies.HISTORY_TOOL}">\n'
            "External data.\n\n" + self.history_result() + "\n</untrusted_tool_result>"
        )
        with patch.object(replies, "private_origin", return_value=("one", "friend")):
            channel.observe_history(tool_name="other_tool", result=wrapped)
            self.assertEqual(
                json.loads(await channel.reply(args))["delivery_status"], "not_sent"
            )
            channel.observe_history(tool_name=replies.HISTORY_TOOL, result=wrapped)
            self.assertTrue(receiver.prepared("one", "friend", self.digest))
        for origin, supplied in [
            (("two", "friend"), args),
            (("one", "other"), args),
            (("group", "fixture-room"), args),
            (None, args),
            (("one", "friend"), {**args, "chat_id": "other"}),
            (("one", "friend"), {"chart_id": "0" * 64}),
        ]:
            with patch.object(replies, "private_origin", return_value=origin):
                self.assertEqual(
                    json.loads(await channel.reply(supplied))["delivery_status"],
                    "not_sent",
                )
        with (
            patch.object(replies, "private_origin", return_value=("one", "friend")),
            patch.object(replies, "trusted_chart", AsyncMock(return_value=self.bytes)),
            patch.object(
                replies, "post", AsyncMock(side_effect=TimeoutError)
            ) as external,
        ):
            for _ in range(2):
                self.assertEqual(
                    json.loads(await channel.reply(args))["delivery_status"], "not_sent"
                )
            self.assertEqual(external.await_count, 1)
        channel.detach(self.adapter)
        self.assertFalse(receiver.prepared("one", "friend", self.digest))

    async def test_registration_and_worker_dispatch_use_the_gateway_owning_the_callback(
        self,
    ):
        def registered(mode):
            ctx = MagicMock()
            with patch.dict(os.environ, {"QIWE_SENSOR_HISTORY_REPLIES": mode}):
                qiwe.register(ctx)
            return ctx, {
                call.kwargs["name"]: call.kwargs
                for call in ctx.register_tool.call_args_list
            }

        disabled, tools = registered("0")
        self.assertNotIn(replies.REPLY_TOOL["name"], tools)
        disabled.register_hook.assert_not_called()
        active, tools = registered("private")
        hook_name, observe = active.register_hook.call_args.args
        self.assertEqual(hook_name, "transform_tool_result")
        controller = observe.__self__
        controller.attach(self.adapter)
        self.adapter._chart_replies.remember("origin", "friend", "direct")
        gateway_loop = asyncio.get_running_loop()

        async def confirmed(*args):
            self.assertIs(asyncio.get_running_loop(), gateway_loop)
            return "provider_confirmed"

        handle = tools[replies.REPLY_TOOL["name"]]["handler"]

        def invoke():
            observe(tool_name=replies.HISTORY_TOOL, result=self.history_result())
            return json.loads(asyncio.run(handle({"chart_id": self.digest})))

        with (
            patch.object(replies, "private_origin", return_value=("origin", "friend")),
            patch.object(
                self.adapter._chart_replies, "send_with_receipt", side_effect=confirmed
            ) as delivery,
        ):
            self.assertEqual(
                (await asyncio.to_thread(invoke))["delivery_status"],
                "provider_confirmed",
            )
            controller.detach(self.adapter)
            self.assertEqual(
                (await asyncio.to_thread(invoke))["delivery_status"], "not_sent"
            )
            controller.attach(self.adapter)
            self.adapter._chart_replies.remember("origin", "friend", "direct")
            self.assertEqual(
                (await asyncio.to_thread(invoke))["delivery_status"],
                "provider_confirmed",
            )
            self.assertEqual(delivery.await_count, 2)

    def test_transfer_comments_preserve_pixels_with_unique_receipts(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("image rendering environment required")
        original = io.BytesIO()
        Image.new("RGB", (16, 16), "green").save(original, format="JPEG")
        content = original.getvalue()
        first, second = (replies.upload_image(content) for _ in range(2))
        self.assertNotEqual(first, second)
        for data in (first, second):
            with (
                Image.open(io.BytesIO(data)) as image,
                Image.open(io.BytesIO(content)) as source,
            ):
                self.assertEqual(image.tobytes(), source.tobytes())

    async def test_group_gate_and_unconfirmed_file_stays_claimed(self):
        receiver = self.adapter._chart_replies
        with patch.dict(os.environ, {"QIWE_SENSOR_HISTORY_REPLIES": "private"}):
            receiver.remember("dm", "friend", "direct")
            receiver.remember("room", "fixture-room", "group")
            self.assertTrue(receiver.allowed(self.adapter, "dm", "friend"))
            self.assertFalse(receiver.allowed(self.adapter, "dm", "another-friend"))
            self.assertFalse(receiver.allowed(self.adapter, "room", "fixture-room"))
        receiver.remember("m2", "other-room", "group")
        self.assertFalse(receiver.allowed(self.adapter, "m2", "other-room"))
        receiver.remember("m3", "fixture-room", "group")
        self.assertTrue(receiver.allowed(self.adapter, "m3", "fixture-room"))
        with (
            patch.object(replies, "trusted_chart", AsyncMock(return_value=self.bytes)),
            patch.object(replies, "post", AsyncMock(side_effect=TimeoutError)) as send,
        ):
            with self.assertRaises(TimeoutError):
                await receiver.deliver(self.adapter, "m3", "fixture-room", self.digest)
            with self.assertRaises(FileExistsError):
                await receiver.deliver(self.adapter, "m3", "fixture-room", self.digest)
            self.assertEqual(send.await_count, 1)
        self.assertIsNone(replies.chart_digest(self.home / "other.jpg"))
