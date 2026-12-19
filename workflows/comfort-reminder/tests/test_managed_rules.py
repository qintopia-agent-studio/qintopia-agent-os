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
from test_comparison import BOTH, FIRE, QUIET, SUN, B, T, mention, warm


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
        for area, lo, hi, period in ((FIRE, 20, 30, 90), (SUN, 24, 30, 90)):
            cycle = {
                "low": lo,
                "high": hi,
                "minutes": period,
                "last": T - period * rules.MINUTE + 4 * rules.MINUTE,
            }
            for temp, ok in (
                (lo, area == SUN),
                (lo + 0.1, True),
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

    def test_first_uses_latest_admin_range_without_restart_or_rebinding_reset(self):
        settings.bind(self.db, "owner")
        for area in (FIRE, SUN):
            self.assertEqual(settings.policy(self.db, area)["minutes"], 90)
        for i, temp in enumerate((20, 20.1, 20.1, 31)):
            tick = T + i * B
            if i == 2:
                code = self.proposal("owner", "把一楼舒适范围改为21到29度，每45分钟一次")
                self.assertIn("下限不含", self.chat("owner", "确认提醒 " + code))
                settings.bind(self.db, "owner")
                self.assertEqual(settings.policy(self.db, FIRE)["minutes"], 45)
                self.assertEqual(settings.policy(self.db, SUN)["minutes"], 90)
            model = Mock(return_value={"draft": "一楼壁炉区20.1℃，书带上了吗？"})
            with patch.object(source, "now_ms", return_value=tick):
                ledger.run_tick(
                    self.db, "shadow", tick,
                    {FIRE: source.Batch([(tick - 1, "temp_current", temp)], device=FIRE),
                     SUN: source.Batch([], device=SUN)},
                    quiet=QUIET, mode="shadow", group_decide=model,
                )
            if i == 1:
                self.assertEqual(model.call_args.args[0]["due"], {FIRE: "first"})
                self.assertIsNone(model.call_args.args[0]["candidates"][FIRE]["signal"])
            else:
                model.assert_not_called()

    def test_early_then_first_then_repeat_and_same_tick_overlap(self):
        settings.bind(self.db, "owner")
        start = T - 7 * rules.HOUR  # 09:00
        self.db.execute("UPDATE resident_grant SET enabled_ms=?", (start - B,))
        transport = Mock(return_value="12345")
        for i, values, kind, text in (
            (0, (18, 18.3, 19), "warming", "一楼壁炉区在回暖，来翻翻书？"),
            (1, (19.1, 19.4, 19.8), None, ""),
            (3, (21,), "first", "一楼壁炉区21℃，来歇歇猫爪。"),
            (8, (21,), None, ""),
            (9, (), None, ""),
            (10, (22,), "repeat", "一楼壁炉区22℃，带本书坐坐？"),
        ):
            tick = start + i * B
            model = Mock(return_value={"draft": text})
            rows = [(tick - (12 - j * 5) * rules.MINUTE, "temp_current", v)
                    for j, v in enumerate(values)]
            with patch.object(source, "now_ms", return_value=tick):
                ledger.run_tick(
                    self.db, "shadow", tick,
                    {FIRE: source.Batch(rows, device=FIRE), SUN: source.Batch([], device=SUN)},
                    quiet=QUIET, mode="shadow", group_decide=model,
                )
            if kind:
                self.assertEqual(model.call_args.args[0]["due"], {FIRE: kind})
                self.assertEqual(delivery.deliver(self.db, self.cfg, transport, lambda: tick), "accepted")
            else:
                model.assert_not_called()
            if i == 0:
                self.assertIsNone(settings.cycle(self.db, FIRE, tick)["last"])
            if i == 3:
                self.assertEqual(rules.due_at(settings.cycle(self.db, FIRE, tick)), start + 9 * B)
        self.assertEqual(transport.call_count, 3)
        self.assertIsNone(settings.cycle(self.db, FIRE, start + 24 * rules.HOUR)["last"])
        for area in (FIRE, SUN):
            rows = [(T - (12 - j * 5) * rules.MINUTE, "temp_current", value)
                    for j, value in enumerate((19.5, 20, 24))]
            c = rules.evaluate({}, area, T, rows, quiet=QUIET)
            self.assertEqual(c["kind"], "first")
            self.assertIsNotNone(c["signal"])

    def test_full_repeat_tied_to_delivery_receipt_and_updated_policy(self):
        settings.bind(self.db, "owner")
        self.db.execute(
            "INSERT INTO resident_attempts VALUES(?,?,?,'accepted','sim-receipt')",
            (T - 6 * B, SUN, T - 6 * B + 4 * rules.MINUTE),
        )
        with patch.object(source, "now_ms", return_value=T + 3 * rules.MINUTE):
            ledger.run_tick(
                self.db,
                "shadow",
                T,
                warm(T),
                quiet=QUIET,
                mode="shadow",
                group_decide=lambda ctx: BOTH,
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
        sent.assert_called_once_with("sim-room", BOTH["draft"])
        self.assertEqual(dict(self.db.execute("SELECT area,kind FROM resident_attempt_areas")), {FIRE: "first", SUN: "repeat"})
        for area in (FIRE, SUN):
            self.assertEqual(settings.cycle(self.db, area, T + B)["last"], T + 4 * rules.MINUTE)

    def test_cooling_cancels_signal_in_same_batch_or_after_failure(self):
        for area, values in ((FIRE, (18, 18.4, 18.8)), (SUN, (19.6, 20, 20.3))):
            rows = [
                (T - n * rules.MINUTE, "temp_current", value)
                for n, value in zip((12, 8, 4), values)
            ]
            cooled = values[-1] - 0.1
            self.assertIsNone(rules.evaluate(
                {}, area, T, rows + [(T - 1, "temp_current", cooled)], quiet=QUIET
            ))
            state = {}
            signal = rules.evaluate(state, area, T, rows, quiet=QUIET)["signal"]
            state["pending"] = {"signal": signal, "since": signal["reported_ms"]}
            self.assertIsNone(rules.evaluate(
                state, area, T + B,
                [(T + 1, "temp_current", cooled),
                 (T + B - 1, "temp_current", values[-1] + 0.1)], quiet=QUIET,
            ))
            self.assertNotIn("pending", state)

    def test_unconfirmed_survives_beijing_midnight_but_success_does_not(self):
        settings.bind(self.db, "owner")
        self.db.execute("UPDATE comfort_policy SET minutes=720")
        night = T + 6 * rules.HOUR
        morning = night + 9 * rules.HOUR
        self.db.execute(
            "INSERT INTO resident_attempts VALUES(?,?,?,'unconfirmed',NULL)",
            (night, FIRE, night),
        )
        self.db.execute(
            "INSERT INTO resident_attempts VALUES(?,?,?,'accepted','1234')",
            (night - 1, SUN, night - 1),
        )
        with patch.object(source, "now_ms", return_value=morning + 1):
            ledger.run_tick(
                self.db, "shadow", morning, warm(morning), quiet=QUIET,
                mode="shadow", group_decide=lambda _: mention(SUN),
            )
        ctx = ledger.comparisons(self.db, "shadow", morning)[0]["context"]
        self.assertEqual(ctx["due"], {SUN: "first"})
        self.assertEqual(settings.cycle(self.db, FIRE, morning)["uncertain"], night)
        self.assertNotIn("uncertain", settings.cycle(self.db, FIRE, night + 12 * rules.HOUR))

    def test_profile_voice_and_all_due_targets(self):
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
            self.assertIn('"due":', messages[1]["content"])
            self.assertNotIn("只选一处", messages[0]["content"])
            with self.assertRaises(ValueError):
                judge.validate_comparison(ctx, mention(SUN))
            for draft in ("一楼壁炉区想下去坐坐。",):
                with self.assertRaises(ValueError):
                    judge.validate_comparison(ctx, {**mention(FIRE), "draft": draft})
