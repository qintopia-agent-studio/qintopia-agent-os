import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import comfort_settings
import ledger
import manual_invitation as manual
import resident_delivery
import rules
from test_comparison import BOTH, FIRE, QUIET, SUN, B, T, warm


class ManualInvitations(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name)
        self.db = ledger.connect(path / "sim.sqlite")
        self.addCleanup(self.db.close)
        env = patch.dict(os.environ, QIWE_HOME_GROUP="sim-room")
        env.start()
        self.addCleanup(env.stop)
        admin = path / "admin.json"
        admin.write_text(json.dumps({"guid": "sim-guid", "actor": "sim-owner"}))
        role = patch.object(manual, "ADMIN_FILE", admin)
        role.start()
        self.addCleanup(role.stop)
        resident_delivery.initialize(self.db)
        self.db.execute(
            "INSERT INTO resident_grant VALUES(1,'sim-room','sim-guid',?)", (T - B,)
        )
        comfort_settings.bind(self.db, account="sim-owner")
        with patch("source.now_ms", return_value=T):
            ledger.run_tick(
                self.db,
                "shadow",
                T,
                warm(T),
                quiet=QUIET,
                group_decide=lambda _: BOTH,
                mode="shadow",
            )
        self.event = {
            "guid": "sim-guid",
            "event": "sim-command",
            "actor": "sim-owner",
            "stable_event": True,
        }
        self.send = Mock(return_value="73101")

    def command(self, now=T, **event):
        return manual.handle(
            self.db, self.event | event, now, self.send, action="send-invitation"
        )

    def test_manual_during_cooldown_counts_once_and_invalidates_automatic_draft(self):
        self.db.execute(
            "INSERT INTO resident_attempts VALUES(?,?,?,'accepted','old-receipt')",
            (T - B, SUN, T - 1000),
        )
        result = self.command()
        self.assertIn("73101", result)
        self.assertNotIn("old-receipt", result)
        room, draft = self.send.call_args.args
        self.assertEqual(room, "sim-room")
        self.assertIn("℃", draft)
        self.assertEqual(self.command(), result)
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(comfort_settings.cycle(self.db, SUN, T)["last"], T)
        self.assertIsNone(comfort_settings.cycle(self.db, FIRE, T)["last"])
        cfg = {"QIWE_HOME_GROUP": "sim-room", "QIWE_GUID": "sim-guid"}
        self.assertEqual(resident_delivery.deliver(self.db, cfg, self.send, lambda: T+1), "settings-changed")
        self.send.assert_called_once()
        self.assertEqual(
            self.db.execute(
                "SELECT COUNT(*) FROM resident_attempts WHERE receipt='73101'"
            ).fetchone()[0],
            1,
        )

    def test_lost_receipt_and_reentrant_duplicate(self):
        def timeout(room, draft):
            self.assertEqual(self.command(), manual.UNKNOWN)
            raise TimeoutError

        self.send.side_effect = timeout
        self.assertEqual(self.command(), manual.UNKNOWN)
        self.assertEqual(self.command(), manual.UNKNOWN)
        self.send.assert_called_once()

    def test_explicit_platform_failure(self):
        self.send.side_effect = resident_delivery.DeliveryRejected()
        self.assertIn("明确返回发送失败", self.command())
        self.assertIn("明确返回发送失败", self.command())
        self.send.assert_called_once()

    def test_other_senders_and_other_profile_cannot_send(self):
        for who in ("guest", "manager"):
            self.assertIn("没有二花管理员权限", self.command(actor=who))
        self.assertIn("没有二花管理员权限", self.command(guid="another-agent"))
        self.assertIn("编号", self.command(stable_event=False))
        with patch.dict(os.environ, QIWE_HOME_GROUP="other-room"):
            self.assertIn("授权", self.command())
        self.send.assert_not_called()

    def test_stale_quiet_or_outside_custom_range(self):
        self.assertIn("没有发送", self.command(T + 31 * rules.MINUTE))
        self.assertIn("静默", self.command(T + 8 * rules.HOUR, event="quiet"))
        self.db.execute("UPDATE comfort_policy SET low=26, high=29")
        self.assertIn("没有发送", self.command(event="outside"))
        self.send.assert_not_called()

    def test_third_floor_uses_window_and_own_reading(self):
        self.db.execute("UPDATE comfort_policy SET low=24 WHERE area=?", (FIRE,))
        self.assertIn("73101", self.command())
        self.assertIn("三楼晴窗山房窗边实测 25℃", self.send.call_args.args[1])

    def test_custom_fireplace_lower_limit_is_exclusive_for_manual_send(self):
        self.db.execute("UPDATE comfort_policy SET low=23 WHERE area=?", (FIRE,))
        self.db.execute("UPDATE comfort_policy SET low=26 WHERE area=?", (SUN,))
        self.assertIn("没有发送", self.command())
        self.send.assert_not_called()
        self.assertIsNone(self.db.execute("SELECT 1 FROM resident_attempts").fetchone())
        self.db.execute("UPDATE comfort_policy SET low=22 WHERE area=?", (FIRE,))
        self.assertIn("73101", self.command(event="lower-limit-changed"))
        self.assertIn("一楼壁炉区实测 23℃", self.send.call_args.args[1])
