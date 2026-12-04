import itertools
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import comfort_settings as settings
import judge
import ledger
import resident_delivery as delivery
import rules
import source
from test_comparison import FIRE, QUIET, SUN, B, T, mention, warm


class ManagedReminderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = ledger.connect(Path(tmp.name) / "sim.sqlite")
        self.addCleanup(self.db.close)
        delivery.initialize(self.db)
        self.db.execute(
            "INSERT INTO resident_grant VALUES(1, 'sim-room','sim-guid',?)", (T - B,)
        )
        self.cfg = {"QIWE_HOME_GROUP": "sim-room", "QIWE_GUID": "sim-guid"}
        self.counter = itertools.count()

    def chat(self, actor, text, event=None, now=T):
        return settings.handle(
            self.db,
            {
                "guid": "sim-guid",
                "actor": actor,
                "event": event or str(next(self.counter)),
                "text": text,
                "label": "同名",
            },
            "active",
            now,
        )

    def proposal(self, actor, msg):
        return re.search(r"确认提醒 ([0-9a-f]+)", self.chat(actor, msg))[1]

    def test_applicant_cannot_self_bind_or_delegate_and_owner_can_revoke(self):
        req = self.chat("owner", "申请绑定舒适区负责人")
        code = re.search(r"编号 ([0-9a-f]+)", req)[1]
        self.assertIsNone(settings.binding(self.db))
        with patch.object(settings.time, "time_ns", return_value=T * 1_000_000):
            settings.bind(self.db, request=code)
        with self.assertRaises(ValueError):
            settings.bind(self.db, "other-owner")
        response = self.chat("alice", "申请管理舒适区提醒", event="request")
        self.assertEqual(
            response, self.chat("alice", "申请管理舒适区提醒", event="request")
        )
        self.assertIn("尚无", self.chat("alice", "把三楼改成每三小时提醒一次"))
        self.chat("owner", "查看提醒申请")
        self.assertIn("已批准", self.chat("owner", "同意刚才这条申请"))
        self.assertIn("只有负责人", self.chat("alice", "查看提醒管理员"))
        confirm = self.proposal("alice", "把三楼改成每三小时提醒一次")
        self.assertIn("没有匹配", self.chat("owner", "确认提醒 " + confirm))
        reply = self.chat("alice", "确认提醒 " + confirm, event="confirm")
        self.assertIn("180 分钟", reply)
        self.assertEqual(
            reply, self.chat("alice", "确认提醒 " + confirm, event="confirm")
        )
        self.assertEqual(settings.policy(self.db, SUN)["version"], 2)
        confirm = self.proposal("alice", "把三楼舒适范围改为 25–30℃")
        self.chat("owner", "谁能改提醒")
        self.assertIn("已撤销", self.chat("owner", "取消他的权限"))
        self.assertIn("尚无", self.chat("alice", "确认提醒 " + confirm))

    def test_conflicting_preview_expiry_and_scoping(self):
        settings.bind(self.db, "owner")
        self.db.execute(
            "INSERT INTO comfort_members VALUES('abc','alice','模拟','manager')"
        )
        old = self.proposal("alice", "把一楼改成每两小时提醒一次")
        new = self.proposal("owner", "把一楼舒适温度改为23至28度，每小时一次")
        self.assertIn("23–28", self.chat("owner", "确认提醒 " + new))
        self.assertIn("刚被更新", self.chat("alice", "确认提醒 " + old))
        code = self.proposal("owner", "把三楼改成每三小时提醒一次")
        self.assertIn("没有匹配", self.chat("owner", "确认提醒 " + code, now=T + B))
        self.assertIn("还没有发过", self.chat("alice", "居民群提醒开了吗"))
        self.db.execute("INSERT INTO runs VALUES('shadow','shadow','[0,1440]')")
        self.assertIn("处于静默", self.chat("owner", "居民群提醒开了吗"))
        self.db.execute("UPDATE resident_grant SET room='elsewhere'")
        self.assertIn("未绑定", self.chat("owner", "谁能改提醒"))

    def test_both_ranges_clock_boundaries_and_stale_data(self):
        for area, lo, hi, period in ((FIRE, 22, 28, 60), (SUN, 24, 30, 120)):
            cycle = {
                "low": lo,
                "high": hi,
                "minutes": period,
                "last": T - period * rules.MINUTE + 4 * rules.MINUTE,
            }
            for temp, ok in (
                (lo, True),
                (hi, True),
                (lo - 0.1, False),
                (hi + 0.1, False),
            ):
                c = rules.evaluate(
                    {},
                    area,
                    T,
                    [(T - 1000, "temp_current", temp)],
                    quiet=QUIET,
                    cycle=cycle,
                )
                self.assertEqual(bool(c), ok)
            self.assertIsNone(rules.evaluate({}, area, T, [], quiet=QUIET, cycle=cycle))
            self.assertIsNone(
                rules.evaluate(
                    {},
                    area,
                    T,
                    [(T - 1000, "temp_current", hi)],
                    quiet=QUIET,
                    cycle={**cycle, "last": T - 1000},
                )
            )

    def test_full_repeat_tied_to_delivery_receipt_and_updated_policy(self):
        settings.bind(self.db, "owner")
        self.db.execute(
            "INSERT INTO resident_attempts VALUES(?,?,?,'accepted','sim-receipt')",
            (T - 8 * B, SUN, T - 8 * B + 4 * rules.MINUTE),
        )
        with patch.object(source, "now_ms", return_value=T + 3 * rules.MINUTE):
            ledger.run_tick(
                self.db,
                "shadow",
                T,
                warm(T),
                quiet=QUIET,
                mode="shadow",
                group_decide=lambda ctx: mention(SUN),
            )
        sent = Mock(return_value="sim-new")
        self.assertEqual(
            delivery.deliver(self.db, self.cfg, sent, lambda: T + 3 * rules.MINUTE),
            "cooldown",
        )
        self.assertEqual(
            delivery.deliver(self.db, self.cfg, sent, lambda: T + 4 * rules.MINUTE),
            "accepted",
        )
        self.assertEqual(
            delivery.deliver(self.db, self.cfg, sent, lambda: T + 5 * rules.MINUTE),
            "already-attempted",
        )
        sent.assert_called_once_with("sim-room", mention(SUN)["draft"])

    def test_profile_voice_and_earliest_due_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            soul = Path(tmp) / ".hermes/profiles/erhua/SOUL.md"
            soul.parent.mkdir(parents=True)
            soul.write_text(
                "## 说话方式\n模拟二花口吻\n## 当前说话人和安全画像\n私有资料\n## 回复风格示例\n模拟风格\n"
            )
            ctx = {
                "tick": T,
                "drafts": [],
                "feedback": [],
                "last_mentioned": None,
                "areas": {
                    area: {"coverage": {}, "temperature": {}, "humidity": {}}
                    for area in (FIRE, SUN)
                },
                "candidates": {
                    area: {
                        "area": area,
                        "kind": "repeat",
                        "temperature": 25,
                        "reported_ms": T - 1,
                        "cycle": {
                            "last": T - 10 * B,
                            "minutes": minutes,
                            "low": 24,
                            "high": 28,
                        },
                    }
                    for area, minutes in ((FIRE, 60), (SUN, 120))
                },
            }
            with (
                patch.object(Path, "home", return_value=Path(tmp)),
                patch.dict(os.environ, QINTOPIA_PROFILE_ID="erhua"),
                patch.object(judge, "_post") as post,
            ):
                judge.judge_comparison(ctx)
            messages = post.call_args.args[0]["messages"]
            self.assertIn("模拟二花口吻", messages[0]["content"])
            self.assertNotIn("私有资料", messages[0]["content"])
            self.assertIn("due_invitation", messages[1]["content"])
            with self.assertRaises(ValueError):
                judge.validate_comparison(ctx, mention(SUN))
            for draft in ("一楼壁炉区想下去坐坐。",):
                with self.assertRaises(ValueError):
                    judge.validate_comparison(ctx, {**mention(FIRE), "draft": draft})
