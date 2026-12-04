import asyncio
import itertools
import json
import os
import sqlite3
import subprocess
import sys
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
                    message_id=None,
                ):
                    message_id = message_id or f"sim-id-{next(ids)}"
                    parsed = ParsedQiWeMessage(
                        True,
                        "direct_message",
                        True,
                        conversation_type=kind,
                        text=text,
                        message_id=message_id,
                        raw_event={"msgServerId": message_id},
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
                await asyncio.to_thread(
                    subprocess.run,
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

                # Run the installed worker CLI against a complete disposable journal.
                # Only the clock and final QiWe transport are replaced.
                state.unlink()
                package = worker.parent
                admin_file = Path(tmp) / ".config/qintopia-agentos/erhua-admin.json"
                admin_file.parent.mkdir(parents=True)
                admin_file.write_text(
                    json.dumps({"guid": "sim-guid", "actor": "sim-owner"})
                )
                with (
                    patch.dict(sys.modules),
                    patch.object(sys, "path", [str(package), *sys.path]),
                ):
                    import comfort_settings
                    import ledger
                    import resident_delivery
                    import source

                    tick = 1_800_000_000_000
                    db = ledger.connect(state)
                    try:
                        resident_delivery.initialize(db)
                        db.execute(
                            "INSERT INTO resident_grant VALUES(1,'sim-room','sim-guid',?)",
                            (tick - 900000,),
                        )
                        comfort_settings.bind(db, account="sim-owner")
                        with patch.object(source, "now_ms", return_value=tick):
                            ledger.run_tick(
                                db,
                                "shadow",
                                tick,
                                {
                                    area: source.Batch(
                                        [(tick - 1000, "temp_current", 23)],
                                        device=area,
                                    )
                                    for area in source.AREAS
                                },
                                quiet=(1380, 420),
                                mode="shadow",
                                group_decide=lambda _: {
                                    "choice": "略过",
                                    "reason": "自动提醒未到点",
                                    "area": None,
                                    "draft": "",
                                },
                            )
                    finally:
                        db.close()
                mock_worker = Path(tmp) / "sim_worker.py"
                mock_worker.write_text(
                    "import json, runpy, sys, time\nfrom pathlib import Path\n"
                    f"sys.path.insert(0, {str(package)!r})\n"
                    "import resident_delivery\n"
                    "def simulate(room, draft):\n"
                    "    with (Path.home() / 'sim-outbox').open('a') as f: f.write(json.dumps([room,draft])+'\\n')\n"
                    "    return '73109'\n"
                    "resident_delivery.send = simulate\n"
                    f"time.time_ns = lambda: {tick} * 1000000\n"
                    f"runpy.run_path({str(worker)!r}, run_name='__main__')\n"
                )
                cmd = "现在往居民群发一条舒适区提醒"
                with patch("adapter.COMFORT_PRIVATE_WORKER", mock_worker):
                    await accept("sim-owner", text="我是二花的管理员吗")
                    self.assertIn("你是二花的管理员", adapter.send.await_args.args[1])
                    await accept("guest", text=cmd)
                    self.assertIn("没有二花管理员权限", adapter.send.await_args.args[1])
                    await accept("sim-owner", text=cmd, message_id="sim-replay")
                    self.assertIn("73109", adapter.send.await_args.args[1])
                    await accept("sim-owner", text=cmd, message_id="sim-replay")
                    self.assertIn("73109", adapter.send.await_args.args[1])
                    os.environ["QINTOPIA_ERHUA_COMFORT_PRIVATE_ADMIN"] = "0"
                    await accept("sim-owner", text=cmd)
                    os.environ["QINTOPIA_ERHUA_COMFORT_PRIVATE_ADMIN"] = "1"
                    await accept("sim-owner", authenticated=False, text=cmd)
                    await accept("sim-owner", kind="group", text=cmd)
                    await accept("sim-owner", text="不要现在往居民群发一条舒适区提醒")
                    await accept("sim-owner", text=cmd)
                    self.assertIn("73109", adapter.send.await_args.args[1])
                    outbox = [
                        json.loads(line)
                        for line in (Path(tmp) / "sim-outbox").read_text().splitlines()
                    ]
                    self.assertEqual(
                        [room for room, _ in outbox], ["sim-room", "sim-room"]
                    )
                    self.assertIn("一楼壁炉区实测 23℃", outbox[0][1])
