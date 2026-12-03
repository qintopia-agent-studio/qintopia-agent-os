import asyncio
import itertools
import os
import subprocess
import sys
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from adapter import ParsedQiWeMessage, QiWeAdapter, QiWeConfig


class PrivateComfortIngress(unittest.IsolatedAsyncioTestCase):
    async def test_authenticated_dm_mount_unmount_and_reinstall(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch(
                "adapter.COMFORT_PRIVATE_WORKER",
                Path(__file__).resolve().parents[3]
                / "workflows/comfort-reminder/comfort_settings.py",
            ),
            patch.dict(
                os.environ,
                {
                    "HOME": tmp,
                    "HERMES_HOME": str(Path(tmp) / ".hermes/profiles/erhua"),
                    "QIWE_HOME_GROUP": "sim-room",
                    "QINTOPIA_ERHUA_COMFORT_PRIVATE_ADMIN": "1",
                },
            ),
        ):
            state = (
                Path(tmp) / ".local/state/qintopia-agentos/erhua-comfort/ledger.sqlite3"
            )
            state.parent.mkdir(parents=True)
            with sqlite3.connect(state) as db:
                db.execute("CREATE TABLE runs(run_id TEXT PRIMARY KEY)")
                db.execute(
                    "CREATE TABLE resident_grant(id INTEGER PRIMARY KEY,guid TEXT,room TEXT)"
                )
                db.execute(
                    "CREATE TABLE resident_attempts(attempted_ms INTEGER,status TEXT,receipt TEXT)"
                )
                db.execute("INSERT INTO resident_attempts VALUES(1,'unconfirmed',NULL)")
                db.execute("INSERT INTO resident_grant VALUES(1,'sim-guid','sim-room')")
            adapter = QiWeAdapter.__new__(QiWeAdapter)
            adapter.qiwe = QiWeConfig(guid="sim-guid")
            adapter._dispatch_tasks = set()
            adapter._schedule_nats_capture = Mock()
            adapter._is_duplicate = Mock(return_value=False)
            adapter._chart_replies = Mock()
            adapter._auditor = Mock()
            adapter.send = AsyncMock()
            adapter._dispatch_message_safe = AsyncMock()
            with patch("adapter._store_recent_message_context"):
                ids = itertools.count()

                async def accept(
                    sender,
                    authenticated=True,
                    kind="direct",
                    text="申请绑定舒适区负责人",
                ):
                    parsed = ParsedQiWeMessage(
                        True,
                        "direct_message",
                        True,
                        conversation_type=kind,
                        text=text,
                        message_id=f"sim-id-{next(ids)}",
                        sender_id=sender,
                        guid="sim-guid",
                    )
                    adapter._accept_parsed_webhook(
                        parsed, ingress_auth_verified=authenticated
                    )
                    await asyncio.gather(*adapter._dispatch_tasks)

                await accept("sim-owner")
                self.assertIn("核对编号", adapter.send.await_args.args[1])
                self.assertEqual(adapter.send.await_args.args[0], "sim-owner")
                adapter.send.reset_mock()
                await accept("sim-owner", False)
                await accept("sim-owner", kind="group")
                await accept("sim-room")
                await accept("sim-owner", text="天气怎么样")
                os.environ["QINTOPIA_ERHUA_COMFORT_PRIVATE_ADMIN"] = "0"
                await accept("sim-owner")
                adapter.send.assert_not_awaited()
                self.assertEqual(adapter._dispatch_message_safe.await_count, 5)
                os.environ["QINTOPIA_ERHUA_COMFORT_PRIVATE_ADMIN"] = "1"
                await accept("sim-owner")
                self.assertIn("核对编号", adapter.send.await_args.args[1])

                worker = (
                    Path(__file__).resolve().parents[3]
                    / "workflows/comfort-reminder/comfort_settings.py"
                )
                subprocess.run(
                    [sys.executable, "-B", str(worker), "bind-owner"],
                    input="sim-owner",
                    text=True,
                    check=True,
                )
                await accept("guest", text="现在是不是静默时段？")
                self.assertIn("结果未确认", adapter.send.await_args.args[1])
                self.assertEqual(adapter.send.await_args.args[0], "guest")
                await accept("guest", text="把一楼改成每两小时提醒一次")
                self.assertIn("尚无修改权限", adapter.send.await_args.args[1])
                await accept("sim-owner", text="把一楼改成每两小时提醒一次")
                prompt = adapter.send.await_args.args[1]
                confirmation = prompt.split("回复“")[1].split("”")[0]
                await accept("sim-owner", text=confirmation)
                self.assertIn("已生效", adapter.send.await_args.args[1])
                self.assertIn("120 分钟", adapter.send.await_args.args[1])
                self.assertTrue(
                    all(
                        call.kwargs["metadata"]["conversation_type"] == "direct"
                        for call in adapter.send.await_args_list
                    )
                )
