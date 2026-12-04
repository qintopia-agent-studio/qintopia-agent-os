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
import resident_delivery as delivery
import rules
import source
from test_comparison import FIRE, QUIET, SKIP, B, T, mention, warm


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
                group_decide=lambda _: mention(FIRE) if decision is None else decision,
                mode=mode,
            )

    def run_delivery(self, now=T + 60_000, cfg=None):
        return delivery.deliver(
            self.db, self.cfg if cfg is None else cfg, self.transport, lambda: now
        )

    def test_simulated_group_and_receipt_then_repeat(self):
        self.review()
        self.assertEqual(self.run_delivery(), "accepted")
        self.transport.assert_called_once_with("sim-room", mention(FIRE)["draft"])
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

    def test_same_area_actual_hour_from_attempt(self):
        self.review()
        self.db.execute(
            "INSERT INTO resident_attempts(tick,area,attempted_ms) VALUES(?,?,?)",
            (T - 4 * B, FIRE, T + 60_000 - rules.HOUR + 1),
        )
        self.assertEqual(self.run_delivery(), "cooldown")
        self.assertEqual(self.run_delivery(T + 60_001), "accepted")

    def test_cooldown_ends_with_reading_over_fifteen_minutes_old(self):
        # Relative to the 11:30 batch: report 11:19:42, poll 11:34:14 and 11:35:14.
        reported = T - (10 * 60 + 18) * 1000
        first_poll = T + (4 * 60 + 14) * 1000
        batches = warm(T)
        batches[FIRE] = source.Batch([(reported, "temp_current", 22.6)], device=FIRE)
        draft = {**mention(FIRE), "draft": "一楼壁炉区22.6℃，有人问就说在陪猫。"}
        self.db.execute(
            "INSERT INTO resident_attempts VALUES(?,?,?,'accepted','sim-prior')",
            (T - rules.HOUR, FIRE, first_poll - rules.HOUR + 1),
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
                group_decide=lambda _: mention(FIRE),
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
        self.review(T + B, SKIP)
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
