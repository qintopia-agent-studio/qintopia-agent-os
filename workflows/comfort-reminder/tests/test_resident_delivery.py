import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ledger
import comfort_settings
import resident_delivery as delivery
import rules
import source
from test_comparison import BOTH, FIRE, QUIET, SUN, B, T, mention, warm


class ResidentDeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "sim.sqlite"
        self.db = ledger.connect(self.path)
        self.addCleanup(self.db.close)
        delivery.initialize(self.db)
        self.cfg = {"QIWE_HOME_GROUP": "sim-room", "QIWE_GUID": "sim-erhua"}
        self.db.execute(
            "INSERT INTO resident_grant VALUES(1,'sim-room','sim-erhua',?)", (T - B,)
        )
        self.transport = Mock(return_value="71001")

    def review(self, tick=T, decision=None, mode="shadow", batches=None):
        with patch.object(source, "now_ms", return_value=tick + 60_000):
            ledger.run_tick(
                self.db,
                "shadow",
                tick,
                warm(tick) if batches is None else batches,
                quiet=QUIET,
                group_decide=lambda _: BOTH if decision is None else decision,
                mode=mode,
            )

    def run_delivery(self, now=T + 60_000, cfg=None):
        return delivery.deliver(
            self.db, self.cfg if cfg is None else cfg, self.transport, lambda: now
        )

    def test_simulated_group_and_receipt_then_repeat(self):
        self.review()
        self.assertEqual(self.run_delivery(), "accepted")
        self.transport.assert_called_once_with("sim-room", BOTH["draft"])
        self.assertEqual(dict(self.db.execute("SELECT area,kind FROM resident_attempt_areas")), {FIRE: "first", SUN: "first"})
        self.assertEqual(self.run_delivery(), "already-attempted")
        self.assertEqual(
            tuple(
                self.db.execute(
                    "SELECT status,receipt FROM resident_attempts"
                ).fetchone()
            ),
            ("accepted", "71001"),
        )

    def test_previous_release_draft_without_required_reading_stays_local(self):
        self.review()
        self.db.execute(
            """UPDATE comparisons SET decision=json_set(decision,'$.draft',?)
               WHERE run_id='shadow' AND tick=?""",
            ("一楼壁炉区适合看书。", T),
        )
        self.assertEqual(self.run_delivery(), "unsafe-text")
        self.transport.assert_not_called()
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM resident_attempts").fetchone()[0], 0
        )

    def test_second_worker_sees_reservation_while_first_waits_for_receipt(self):
        self.review()

        def while_sending(room, draft):
            with closing(ledger.connect(self.path)) as second:
                self.assertEqual(
                    second.execute("SELECT status FROM resident_attempts").fetchone()[
                        0
                    ],
                    "unconfirmed",
                )
                other_send = Mock()
                self.assertEqual(
                    delivery.deliver(second, self.cfg, other_send, lambda: T + 60_001),
                    "already-attempted",
                )
                other_send.assert_not_called()
            return "71002"

        self.transport.side_effect = while_sending
        self.assertEqual(self.run_delivery(), "accepted")
        self.transport.assert_called_once()
        self.assertEqual(
            tuple(
                self.db.execute(
                    "SELECT status,receipt FROM resident_attempts"
                ).fetchone()
            ),
            ("accepted", "71002"),
        )

    def test_timeout_does_not_replay_even_after_restart(self):
        self.review()
        self.transport.side_effect = subprocess.TimeoutExpired("send", 25)
        self.assertEqual(self.run_delivery(), "unconfirmed")
        with closing(ledger.connect(self.path)) as reopened:
            self.assertEqual(
                delivery.deliver(
                    reopened, self.cfg, self.transport, lambda: T + 120_000
                ),
                "already-attempted",
            )
        self.transport.assert_called_once()

    def test_crash_after_joint_reservation_blocks_both_without_faking_a_receipt(self):
        comfort_settings.bind(self.db, "owner")
        self.review()
        self.transport.side_effect = SystemExit
        with self.assertRaises(SystemExit):
            self.run_delivery()
        with closing(ledger.connect(self.path)) as reopened:
            self.assertEqual(
                delivery.deliver(reopened, self.cfg, self.transport, lambda: T + 120_000),
                "already-attempted",
            )
            for area in source.AREAS:
                cycle = comfort_settings.cycle(reopened, area, T + B)
                self.assertIsNone(cycle["last"])
                self.assertEqual(cycle["uncertain"], T + 60_000)
        self.review(T + B)
        self.assertEqual(self.run_delivery(T + B + 60_000), "idle")
        self.transport.assert_called_once()

    def test_generation_failure_keeps_short_lived_warming_signal_across_shadow_ticks(self):
        start = T - 31 * B  # 08:15 北京时间
        self.db.execute("UPDATE resident_grant SET enabled_ms=?", (start - B,))
        comfort_settings.bind(self.db, "owner")
        rows = [(start - n * rules.MINUTE, "temp_current", v)
                for n, v in ((12, 19.4), (7, 19.9), (2, 20.2))]
        batches = {FIRE: source.Batch([], device=FIRE), SUN: source.Batch(rows, device=SUN)}
        with patch.object(source, "now_ms", return_value=start), self.assertRaises(RuntimeError):
            ledger.run_tick(
                self.db, "shadow", start, batches, quiet=QUIET, mode="shadow",
                group_decide=Mock(side_effect=RuntimeError("模拟私有错误内容")),
            )
        self.assertEqual(tuple(self.db.execute(
            "SELECT stage,category FROM review_failures"
        ).fetchone()), ("generate", "RuntimeError"))
        self.assertEqual(self.run_delivery(start + rules.MINUTE), "idle")
        self.transport.assert_not_called()
        tick = start + B
        batches[SUN] = source.Batch([(tick - 1000, "temp_current", 20.4)], device=SUN)
        draft = {"draft": "三楼晴窗山房窗边在回暖，来坐坐吗？"}
        self.review(tick, draft, batches=batches)
        ctx = ledger.comparisons(self.db, "shadow", tick)[0]["context"]
        self.assertEqual(ctx["due"], {SUN: "sun"})
        self.assertEqual(ctx["candidates"][SUN]["temperature"], 20.4)
        self.assertEqual(self.run_delivery(tick + rules.MINUTE), "accepted")
        self.transport.assert_called_once_with("sim-room", draft["draft"])
        self.assertIsNone(comfort_settings.cycle(self.db, SUN, tick)["last"])
        batches[SUN] = source.Batch([(tick + B - 1, "temp_current", 20.6)], device=SUN)
        self.review(tick+B, batches=batches)
        self.assertEqual(self.run_delivery(tick + B + rules.MINUTE), "idle")

    def test_invalid_draft_does_not_consume_first_and_changed_second_area_blocks_group(self):
        comfort_settings.bind(self.db, "owner")
        with self.assertRaises(ValueError):
            self.review(decision={"draft": "一楼壁炉区25℃，三楼晴窗山房窗边23℃。"})
        self.assertEqual(self.run_delivery(), "idle")
        self.review(T+B)
        self.assertEqual(ledger.comparisons(self.db, "shadow", T+B)[0]["context"]["due"],
                         {FIRE: "first", SUN: "first"})
        self.db.execute("UPDATE comfort_policy SET minutes=120, version=version+1 WHERE area=?", (SUN,))
        self.assertEqual(self.run_delivery(T + B + 1), "settings-changed")
        self.transport.assert_not_called()
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM resident_attempts").fetchone()[0], 0)

    def test_both_repeat_wait_for_later_due_and_share_one_receipt(self):
        comfort_settings.bind(self.db, "owner")
        self.db.executemany(
            "INSERT INTO resident_attempts VALUES(?,?,?,'accepted','simulated')",
            [(T - 7*B, FIRE, T - 6*B + rules.MINUTE), (T - 6*B, SUN, T - 6*B + 5*rules.MINUTE)],
        )
        self.review()
        self.assertEqual(self.run_delivery(T + 5 * rules.MINUTE - 1), "cooldown")
        self.assertEqual(self.run_delivery(T + 5 * rules.MINUTE), "accepted")
        self.transport.assert_called_once_with("sim-room", BOTH["draft"])
        self.assertEqual(dict(self.db.execute("SELECT area,kind FROM resident_attempt_areas")),
                         {FIRE: "repeat", SUN: "repeat"})

    def test_old_single_area_receipts_use_frozen_evidence_and_manual_history(self):
        comfort_settings.bind(self.db, "owner")
        self.db.execute("INSERT INTO runs VALUES('shadow','shadow','[1380,420]')")
        for i, area, kind, temp in (
            (3, FIRE, "aside", 23),
            (2, FIRE, "warming", 19),
            (1, SUN, "aside", 22),
        ):
            tick = T - i * B
            old = {"kind": kind, "temperature": temp, "cycle": rules.default_cycle(area)}
            self.db.execute(
                """INSERT INTO batches(run_id,tick,area,status,state,candidate)
                   VALUES('shadow',?,?,'decided','{}',?)""",
                (tick, area, json.dumps(old)),
            )
            self.db.execute(
                "INSERT INTO resident_attempts VALUES(?,?,?,'accepted','123')",
                (tick, area, tick),
            )
        self.assertEqual(comfort_settings.cycle(self.db, FIRE, T)["last"], T - 3 * B)
        self.assertIsNone(comfort_settings.cycle(self.db, SUN, T)["last"])
        self.db.execute(
            "INSERT INTO resident_attempts VALUES(?,?,?,'accepted','124')",
            (T - 1, SUN, T - 1),
        )
        self.assertEqual(comfort_settings.cycle(self.db, SUN, T)["last"], T - 1)

    def test_second_area_report_before_grant_blocks_whole_batch(self):
        bat = warm(T)
        bat[SUN] = source.Batch([(T - B, "temp_current", 25)], device=SUN)
        self.review(batches=bat)
        self.assertEqual(self.run_delivery(), "idle")
        self.transport.assert_not_called()

    def test_old_records_without_cycle_and_original_inclusive_repeat(self):
        self.db.execute("INSERT INTO runs VALUES('shadow','shadow','[1380,420]')")
        for i, area, candidate, expected in (
            (3, SUN, {"kind": "aside", "temperature": 22}, None),
            (2, FIRE, {"kind": "warming", "temperature": 23}, T - 2 * B),
            (1, FIRE, {"kind": "repeat", "temperature": 22,
                       "cycle": {"low": 22, "high": 28}}, T - B),
        ):
            tick = T - i * B
            self.db.execute(
                """INSERT INTO batches(run_id,tick,area,status,state,candidate)
                   VALUES('shadow',?,?,'decided','{}',?)""",
                (tick, area, json.dumps(candidate)),
            )
            self.db.execute(
                "INSERT INTO resident_attempts VALUES(?,?,?,'accepted','123')",
                (tick, area, tick),
            )
            self.assertEqual(comfort_settings.cycle(self.db, area, T)["last"], expected)

    def test_repeat_due_at_14_45_does_not_block_other_first(self):
        due = T + 14 * rules.MINUTE + 45_000
        self.db.execute(
            "INSERT INTO resident_attempts VALUES(?,?,?,'accepted','123')",
            (T - 6 * B, SUN, due - 6 * B),
        )
        self.review(decision=mention(FIRE))
        self.assertEqual(self.run_delivery(), "accepted")
        self.review(T + B, decision=mention(SUN))
        self.assertEqual(self.run_delivery(T + B + 10_000), "accepted")
        self.assertEqual(self.transport.call_count, 2)

    def test_shared_receipt_then_independent_45_and_90_minute_deliveries(self):
        comfort_settings.bind(self.db, "owner")
        self.db.execute("UPDATE comfort_policy SET minutes=45 WHERE area=?", (FIRE,))
        self.transport.side_effect = ["111", "222", "333"]
        for n, draft, expected in (
            (0, BOTH, {FIRE: "first", SUN: "first"}),
            (3, mention(FIRE), {FIRE: "repeat"}),
            (6, {"draft": "三楼晴窗山房窗边25℃，一楼壁炉区23℃，带本书来？"},
             {FIRE: "repeat", SUN: "repeat"}),
        ):
            tick = T + n * B
            self.review(tick, decision=draft)
            self.assertEqual(self.run_delivery(tick + 10_000), "accepted")
            self.assertEqual(dict(self.db.execute(
                "SELECT area,kind FROM resident_attempt_areas WHERE tick=?", (tick,)
            )), expected)
            for area in (FIRE, SUN):
                last = T if area == SUN and n == 3 else tick
                self.assertEqual(comfort_settings.cycle(self.db, area, tick)["last"], last + 10_000)
        self.assertEqual(self.transport.call_count, 3)

    def test_rejected_joint_delivery_not_replayed_but_new_readings_qualify(self):
        self.review()
        self.transport.side_effect = [delivery.DeliveryRejected(), "1234"]
        self.assertEqual(self.run_delivery(), "rejected")
        with closing(ledger.connect(self.path)) as reopened:
            attempt = reopened.execute(
                "SELECT status,receipt FROM resident_attempts WHERE tick=?", (T,)
            ).fetchone()
            self.assertEqual(tuple(attempt), ("rejected", None))
            self.assertEqual(delivery.deliver(
                reopened, self.cfg, self.transport, lambda: T + 2 * rules.MINUTE
            ), "already-attempted")
            for area in source.AREAS:
                cycle = comfort_settings.cycle(reopened, area, T)
                self.assertIsNone(cycle["last"])
                self.assertNotIn("uncertain", cycle)
        self.review(T + B)
        self.assertEqual(self.run_delivery(T + B + rules.MINUTE), "accepted")
        self.assertEqual(self.transport.call_count, 2)

    def test_two_model_replays_ignore_each_other_and_live_receipts(self):
        self.review()
        self.assertEqual(self.run_delivery(), "accepted")

        def history():
            return [self.db.execute(sql).fetchall() for sql in (
                "SELECT * FROM resident_attempts", "SELECT * FROM resident_attempt_areas"
            )]

        before = history()
        for run_id, start in (("sim-one", T + B), ("sim-two", T + 2 * B)):
            model = Mock(return_value=BOTH)
            for tick in (start, start + B):
                ledger.run_tick(
                    self.db, run_id, tick, warm(tick), quiet=QUIET, mode="replay",
                    judge_source=ledger.MODEL_REPLAY, group_decide=model,
                )
            model.assert_called_once()
            ctx = model.call_args.args[0]
            self.assertEqual(ctx["drafts"], [])
            self.assertEqual(ctx["due"], {FIRE: "first", SUN: "first"})
            decision = ledger.comparisons(self.db, run_id, start)[0]["decision"]
            self.assertEqual(decision["simulated_ms"], start)
        self.review(T + B)
        self.assertEqual(self.run_delivery(T + B + rules.MINUTE), "idle")
        self.assertEqual(history(), before)
        self.transport.assert_called_once()

    def test_unconfirmed_blocks_until_actual_interval_from_attempt(self):
        self.db.execute(
            "INSERT INTO resident_attempts(tick,area,attempted_ms) VALUES(?,?,?)",
            (T - 6 * B, FIRE, T + 60_000 - 6 * B + 1),
        )
        self.review()
        self.assertEqual(self.run_delivery(), "cooldown")
        self.assertEqual(self.run_delivery(T + 60_001), "accepted")

    def test_cooldown_ends_with_reading_over_fifteen_minutes_old(self):
        # Relative to the 11:30 batch: report 11:19:42, poll 11:34:14 and 11:35:14.
        reported = T - (10 * 60 + 18) * 1000
        first_poll = T + (4 * 60 + 14) * 1000
        batches = warm(T)
        batches[SUN] = source.Batch([], device=SUN)
        batches[FIRE] = source.Batch([(reported, "temp_current", 22.6)], device=FIRE)
        draft = {**mention(FIRE), "draft": "一楼壁炉区22.6℃，有人问就说在陪猫。"}
        self.db.execute(
            "INSERT INTO resident_attempts VALUES(?,?,?,'accepted','sim-prior')",
            (T - 6 * B, FIRE, first_poll - 6 * B + 1),
        )
        self.review(decision=draft, batches=batches)
        self.assertEqual(self.run_delivery(first_poll), "cooldown")
        self.assertEqual(self.run_delivery(first_poll + rules.MINUTE), "accepted")
        self.assertEqual(
            self.run_delivery(first_poll + 2 * rules.MINUTE), "already-attempted"
        )
        self.transport.assert_called_once_with("sim-room", draft["draft"])

    def test_thirty_minute_inclusive_age_and_late_review(self):
        for age, fresh in (
            (-1, False),
            (30 * rules.MINUTE, True),
            (30 * rules.MINUTE + 1, False),
        ):
            self.assertEqual(rules.reading_is_fresh(T - age, T), fresh)
        # Judge runs late in the current quarter; its real observation is 20 minutes old.
        batches = warm(T)
        batches[FIRE] = source.Batch(
            [(T - 12 * rules.MINUTE, "temp_current", 23)], device=FIRE
        )
        with patch.object(source, "now_ms", return_value=T + 8 * rules.MINUTE):
            ledger.run_tick(
                self.db,
                "shadow",
                T,
                batches,
                quiet=QUIET,
                group_decide=lambda _: BOTH,
                mode="shadow",
            )
        self.assertEqual(self.run_delivery(T + 9 * rules.MINUTE), "accepted")

    def test_no_old_report_after_enable_or_stale_tick(self):
        self.review()
        self.assertEqual(self.run_delivery(T + B), "idle")
        self.db.execute("UPDATE resident_grant SET enabled_ms=?", (T - 999,))
        self.assertEqual(self.run_delivery(), "idle")
        self.transport.assert_not_called()

    def test_replay_never_sends(self):
        self.review(mode="replay")
        self.assertEqual(self.run_delivery(), "idle")
        self.transport.assert_not_called()

    def test_room_account_change_or_disabled(self):
        self.review()
        for key in self.cfg:
            with self.assertRaises(ValueError):
                self.run_delivery(cfg={**self.cfg, key: "other"})
        self.db.execute("DELETE FROM resident_grant")
        self.assertEqual(self.run_delivery(), "idle")
        self.transport.assert_not_called()

    def test_no_new_data_and_skip(self):
        self.review(
            batches={area: source.Batch([], "incomplete") for area in source.AREAS}
        )
        self.assertEqual(self.run_delivery(), "idle")
        self.review(T + B, batches={area: source.Batch([], device=area) for area in source.AREAS})
        self.assertEqual(self.run_delivery(T + B + 60_000), "idle")
        self.transport.assert_not_called()

    def test_beijing_quiet_boundaries(self):
        # T is 16:00 in Beijing. Check 23:00, 06:59, and next-day 07:00.
        for tick in (T + 7 * rules.HOUR, T + 15 * rules.HOUR - B):
            self.review(tick)
            self.assertEqual(self.run_delivery(tick + B - 1), "idle")
        self.transport.assert_not_called()
        self.review(T + 15 * rules.HOUR)
        self.assertEqual(self.run_delivery(T + 15 * rules.HOUR + 60_000), "accepted")

    def test_enable_checks_group_name_and_never_backdates(self):
        response = Mock(status=200)

        def room_reply(name):
            return json.dumps(
                {
                    "code": 0,
                    "data": {"roomList": [{"roomId": "sim-room", "roomName": name}]},
                }
            ).encode()

        cfg = {**self.cfg, "QIWE_TOKEN": "simulated"}
        with patch.object(delivery.http.client, "HTTPSConnection") as connect:
            connect.return_value.getresponse.return_value = response
            response.read.return_value = room_reply("另一个群")
            with self.assertRaises(ValueError):
                delivery.enable(self.db, cfg)
            response.read.return_value = room_reply(delivery.ROOM_NAME)
            delivery.enable(self.db, cfg)
            self.assertEqual(
                self.db.execute("SELECT enabled_ms FROM resident_grant").fetchone()[0],
                T - B,
            )
            self.db.execute("DELETE FROM resident_grant")
            with patch.object(source, "now_ms", return_value=T + 1):
                delivery.enable(self.db, cfg)
            self.assertEqual(
                self.db.execute("SELECT enabled_ms FROM resident_grant").fetchone()[0],
                T + 1,
            )
            self.assertEqual(
                json.loads(connect.return_value.request.call_args.args[2])["method"],
                "/room/batchGetRoomDetail",
            )

    def test_platform_receipt_required(self):
        ok = {
            "success": True,
            "raw_response": {
                "code": 0,
                "data": {"isSendSuccess": 1, "msgServerId": "71001"},
            },
        }
        for body, receipt in (
            (ok, "71001"),
            ({**ok, "chat_id": "other"}, None),
            ({**ok, "raw_response": {"code": 0, "data": [{"isSendSuccess": 1, "msgServerId": 123}]}}, "123"),
            ({**ok, "raw_response": {"code": 0, "data": {"isSendSuccess": 0, "msgServerId": 123}}}, None),
            ({**ok, "raw_response": {"code": 0, "data": {"isSendSuccess": 1, "msgServerId": 123, "toId": "elsewhere"}}}, None),
            ({"success": True}, None),
            ({"success": True, "raw_response": {"dryRun": True}}, None),
        ):
            with patch.object(
                subprocess,
                "run",
                return_value=subprocess.CompletedProcess([], 0, json.dumps(body)),
            ) as run:
                self.assertEqual(
                    delivery.send("sim-room", "一楼可以歇会儿啦。"), receipt
                )
                self.assertIn("qiwe:sim-room", run.call_args.args[0])
                self.assertEqual(run.call_args.kwargs["input"], "一楼可以歇会儿啦。")
