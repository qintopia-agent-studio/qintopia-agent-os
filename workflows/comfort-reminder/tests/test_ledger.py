import concurrent.futures
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ledger
import source

DAY = 1_800_000_000_000
B = source.BATCH_MS
FIRST, THIRD = source.AREAS
QUIET = (0, 5)  # DAY occurs at 16:00 Beijing.
SKIP = {"choice": "略过", "reason": "已有同样的观察。", "draft": ""}
DRAFT = {
    "choice": "值得招呼",
    "reason": "出现新的变化。",
    "draft": "一楼壁炉边暖和起来啦。",
}


def batches(tick, *, status="complete", temperature=23):
    return {
        FIRST: source.Batch(
            [(tick - 100, "temp_current", temperature)], status, "fire"
        ),
        THIRD: source.Batch([], device="window"),
    }


class Journal(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "journal.db"
        self.db = ledger.connect(self.path)
        self.addCleanup(self.db.close)

    def run_batch(self, tick=DAY, *, batch=None, decide=None, mode="replay"):
        return ledger.run_tick(
            self.db,
            "trial",
            tick,
            batch or batches(tick),
            quiet=QUIET,
            decide=decide or (lambda c, ctx: SKIP),
            mode=mode,
        )

    def test_retry_pins_evidence_and_survives_restart(self):
        failing = Mock(side_effect=RuntimeError("model unavailable"))
        with self.assertRaises(RuntimeError):
            self.run_batch(decide=failing)
        first = ledger.records(self.db, "trial")[0]
        self.assertEqual(first["status"], "pending")
        self.assertEqual(first["candidate"]["temperature"], 23)
        with self.assertRaisesRegex(ValueError, "依序"):
            self.run_batch(DAY + B)
        seen = Mock(return_value=DRAFT)
        with ledger.connect(self.path) as reopened:
            result = ledger.run_tick(
                reopened,
                "trial",
                DAY,
                batches(DAY, temperature=12),
                quiet=QUIET,
                decide=seen,
                mode="replay",
            )
        self.assertEqual(result[0]["candidate"], first["candidate"])
        seen.assert_called_once()
        self.assertEqual(self.run_batch(decide=failing), result)
        for k in range(1, 4):
            self.assertIsNone(
                self.run_batch(DAY + B * k, decide=failing)[0]["candidate"]
            )
        self.assertEqual(
            self.run_batch(DAY + B * 4)[0]["candidate"]["last_draft_tick"], DAY
        )
        self.assertEqual(len(ledger.records(self.db, "trial")), 10)

    def test_concurrent_calls_produce_one_decision(self):
        count = Mock(return_value=SKIP)
        barrier = threading.Barrier(2)

        def worker():
            db = ledger.connect(self.path)
            try:
                barrier.wait(timeout=10)
                return ledger.run_tick(
                    db, "trial", DAY, batches(DAY), quiet=QUIET, decide=count
                )
            finally:
                db.close()

        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            entries = [
                f.result(timeout=15) for f in [pool.submit(worker), pool.submit(worker)]
            ]
        count.assert_called_once()
        self.assertEqual(entries[0], entries[1])

    def test_missing_and_feedback_are_separate_from_original(self):
        self.run_batch()
        ledger.add_feedback(
            self.db,
            "trial",
            FIRST,
            DAY,
            kind="candidate",
            known_at=DAY + 2 * B,
            fact="确认",
            timing="早了",
            note="有人刚点火。",
        )
        for _ in range(2):
            ledger.add_feedback(
                self.db,
                "trial",
                FIRST,
                DAY - 2 * B,
                kind="missed",
                known_at=DAY + B,
                timing="晚了",
                note="有人报告此前已有变化。",
            )
        self.assertEqual(len(ledger.feedbacks(self.db, "trial")), 2)
        current = self.run_batch(DAY + B)[0]
        self.assertEqual(
            [f["kind"] for f in current["context"]["feedback"]], ["missed"]
        )
        self.assertEqual(
            [f["kind"] for f in self.run_batch(DAY + 2 * B)[0]["context"]["feedback"]],
            ["missed", "candidate"],
        )
        self.assertFalse(self.run_batch()[0]["context"]["feedback"])
        with self.assertRaisesRegex(ValueError, "没有对应"):
            ledger.add_feedback(
                self.db, "trial", THIRD, DAY, kind="candidate", known_at=DAY
            )

    def test_shadow_retries_coverage_and_expires_missed_reviews(self):
        with patch.object(source, "now_ms", return_value=DAY + 100):
            self.assertEqual(
                self.run_batch(mode="shadow", batch=batches(DAY, status="incomplete"))[
                    0
                ]["status"],
                "incomplete",
            )
            with self.assertRaises(RuntimeError):
                self.run_batch(
                    mode="shadow", decide=Mock(side_effect=RuntimeError("offline"))
                )
        with patch.object(source, "now_ms", return_value=DAY + 2 * B + 100):
            self.run_batch(DAY + 2 * B, mode="shadow")
            self.assertEqual(
                ledger.records(self.db, "trial", tick=DAY)[0]["status"], "expired"
            )
            with self.assertRaisesRegex(ValueError, "过时"):
                self.run_batch(DAY, mode="shadow")
        with self.assertRaisesRegex(ValueError, "模式"):
            self.run_batch(DAY + 3 * B, mode="replay")

    def test_run_provenance_and_bounded_rolling_state(self):
        identity = "reviewed:" + "a" * 64
        for i in range(5):
            tick = DAY + B * i
            ledger.run_tick(
                self.db,
                "review",
                tick,
                batches(tick),
                quiet=QUIET,
                decide=lambda c, ctx: SKIP,
                judge_source=identity,
            )
        self.assertEqual(ledger.run_info(self.db, "review")["judge_source"], identity)
        with self.assertRaisesRegex(ValueError, "判断来源"):
            ledger.run_tick(
                self.db,
                "review",
                DAY + B * 5,
                batches(DAY + B * 5),
                quiet=QUIET,
                decide=lambda c, ctx: SKIP,
            )
        historic_states = self.db.execute(
            "SELECT count(*) FROM batches WHERE tick<? AND state<>'{}'", (DAY + B * 3,)
        ).fetchone()[0]
        self.assertEqual(historic_states, 0)
        self.assertEqual(
            ledger.records(self.db, "review")[0]["candidate"]["temperature"], 23
        )

    def test_shadow_checks_actual_quiet_time_before_and_after_model(self):
        quiet = (16 * 60 + 2, 18 * 60)
        for run_id, before in (
            ("already-quiet", True),
            ("crossed-during-judgment", False),
        ):
            clock = [DAY + (3 * 60_000 if before else 60_000)]

            def decide(*args, clock=clock):
                clock[0] = DAY + 3 * 60_000
                return DRAFT

            model = Mock(side_effect=decide)
            with patch.object(
                source, "now_ms", side_effect=lambda clock=clock: clock[0]
            ):
                first = ledger.run_tick(
                    self.db,
                    run_id,
                    DAY,
                    batches(DAY),
                    quiet=quiet,
                    decide=model,
                    mode="shadow",
                )[0]
            self.assertEqual(model.call_count, 0 if before else 1)
            self.assertEqual(first["status"], "quiet")
            self.assertIsNone(first["decision"])

    def test_quiet_change_preserves_shadow_cooldown_and_history(self):
        changed = (1, 120)
        with patch.object(source, "now_ms", return_value=DAY + 100):
            self.run_batch(mode="shadow", decide=lambda c, ctx: DRAFT)
            with self.assertRaisesRegex(ValueError, "下一个"):
                ledger.run_tick(
                    self.db,
                    "trial",
                    DAY,
                    batches(DAY),
                    quiet=changed,
                    decide=Mock(),
                    mode="shadow",
                )
        reject_call = Mock(side_effect=AssertionError("cooldown must survive"))
        for step in (1, 2, 3, 4):
            tick = DAY + step * B
            with patch.object(source, "now_ms", return_value=tick + 100):
                row = ledger.run_tick(
                    self.db,
                    "trial",
                    tick,
                    batches(tick),
                    quiet=changed,
                    decide=(reject_call if step < 4 else lambda c, ctx: SKIP),
                    mode="shadow",
                )[0]
            self.assertEqual(row["quiet"], list(changed))
        self.assertEqual(row["candidate"]["last_draft_tick"], DAY)
        self.assertEqual(
            ledger.records(self.db, "trial", tick=DAY)[0]["quiet"], list(QUIET)
        )
        self.assertEqual(ledger.run_info(self.db, "trial")["quiet"], list(changed))
        ledger.run_tick(
            self.db,
            "history",
            DAY,
            batches(DAY),
            quiet=QUIET,
            decide=lambda c, ctx: SKIP,
        )
        with self.assertRaisesRegex(ValueError, "静默时段"):
            ledger.run_tick(
                self.db,
                "history",
                DAY + B,
                batches(DAY + B),
                quiet=changed,
                decide=reject_call,
            )

    def test_group_context_includes_previous_area_and_same_tick_across_retry(self):
        both = batches(DAY)
        both[THIRD] = source.Batch([(DAY - 50, "temp_current", 24)], device="window")
        seen = []

        def fail_second(c, ctx):
            seen.append((c["area"], ctx["drafts"]))
            if c["area"] == FIRST:
                return DRAFT
            raise RuntimeError("offline")

        with self.assertRaisesRegex(RuntimeError, "offline"):
            self.run_batch(batch=both, decide=fail_second)
        draft = {"area": FIRST, "tick": DAY, "draft": DRAFT["draft"]}
        self.assertEqual(seen, [(FIRST, []), (THIRD, [draft])])
        confirmed = Mock(return_value=SKIP)
        retried = self.run_batch(batch=both, decide=confirmed)
        confirmed.assert_called_once()
        self.assertEqual(retried[1]["context"]["drafts"], [draft])
        warm = batches(DAY + B)
        warm[THIRD] = source.Batch(
            [(DAY + B - 50, "temp_current", 24)], device="window"
        )
        third = self.run_batch(DAY + B, batch=warm)[1]
        self.assertEqual(third["context"]["drafts"], [draft])
        self.assertIsNone(third["candidate"]["last_draft_tick"])

    def test_failed_coverage_or_device_change_cannot_join_rise(self):
        start = {
            FIRST: source.Batch([(DAY - 3_000, "temp_current", 15)], device="one"),
            THIRD: source.Batch([]),
        }
        self.run_batch(batch=start)
        k = DAY + B
        swapped = {
            FIRST: source.Batch(
                [
                    (k - B + 180_000, "temp_current", 15.4),
                    (k - B + 420_000, "temp_current", 15.8),
                ],
                device="two",
            ),
            THIRD: source.Batch([]),
        }
        self.assertIsNone(self.run_batch(k, batch=swapped)[0]["candidate"])


class Archive(unittest.TestCase):
    def rows(self, intervals, observations):
        return [
            (FIRST, device, a, b, None, None, None) for device, a, b in intervals
        ] + [
            (FIRST, device, ms, None, code, value, unit)
            for device, ms, code, value, unit in observations
        ]

    def test_coverage_union_units_and_multi_device(self):
        pg = Mock()
        pg.execute.return_value = self.rows(
            [("1", DAY - B, DAY - 20), ("1", DAY - 20, DAY)],
            [("1", DAY - 100, "temp_current", 77, "°F")],
        )
        a, b = source.read_batch(pg, DAY).values()
        self.assertEqual(
            (a.rows, a.status, b.status),
            ([(DAY - 100, "temp_current", 25.0)], "complete", "incomplete"),
        )
        pg.execute.return_value.append((FIRST, "2", DAY - B, DAY, None, None, None))
        self.assertEqual(source.read_batch(pg, DAY)[FIRST].status, "ambiguous")
        pg.execute.return_value = self.rows(
            [("1", DAY - B, DAY - 20), ("1", DAY - 19, DAY)], []
        )
        self.assertEqual(source.read_batch(pg, DAY)[FIRST].status, "incomplete")

    def test_registered_devices_and_no_historical_shadow(self):
        profiles = {
            "climate": {"temp_current": {}},
            "alarm": {"smoke_sensor_state": {}},
        }
        devices = [
            {"profile": "climate", "area": "3楼活动区", "device_id": "sky"},
            {"profile": "climate", "area": FIRST, "device_id": "fire"},
            {"profile": "alarm", "area": FIRST, "device_id": "alarm"},
        ]
        with patch.object(
            source.sensors, "load_registry", return_value=(devices, profiles)
        ):
            self.assertEqual(source.registered_devices(), {FIRST: "fire", THIRD: "sky"})
            devices.append(dict(devices[0], device_id="other"))
            with self.assertRaisesRegex(ValueError, "唯一|恰好"):
                source.registered_devices()
        with (
            patch.object(source, "now_ms", return_value=DAY + B),
            self.assertRaisesRegex(ValueError, "刚结束"),
        ):
            source.read_batch(
                Mock(), DAY, mode="shadow", devices={FIRST: "fire", THIRD: "sky"}
            )

    def test_simultaneous_start_waits_for_collector_commit(self):
        pg = Mock()
        partial = self.rows([("fire", DAY - B, DAY - 1)], [])
        ready = self.rows(
            [("fire", DAY - B, DAY + 5000)],
            [("fire", DAY - 100, "temp_current", 23, "℃")],
        )
        ready.append((THIRD, "window", DAY - B, DAY + 5000, None, None, None))
        pg.execute.side_effect = [partial, ready]
        with (
            patch.object(source, "now_ms", return_value=DAY + 8000),
            patch.object(source.time, "sleep"),
        ):
            result = source.read_batch(
                pg,
                DAY,
                mode="shadow",
                devices={FIRST: "fire", THIRD: "window"},
                wait_seconds=60,
            )
        self.assertEqual(result[FIRST].rows, [(DAY - 100, "temp_current", 23.0)])
        self.assertEqual(pg.execute.call_count, 2)


TEST_DSN = os.getenv("SENSOR_HISTORY_TEST_DSN") or (
    os.getenv("QINTOPIA_TEST_RUN_DIR") and os.getenv("QINTOPIA_SIDECAR_DATABASE_URL")
)


@unittest.skipUnless(
    TEST_DSN, "requires a disposable PostgreSQL with sensor history schema"
)
class PostgreSQLSource(unittest.TestCase):
    def test_model_replay_only_sees_the_cloud_snapshot_available_by_cron_time(self):
        import psycopg

        with psycopg.connect(TEST_DSN) as pg:
            for table in ("coverage", "observations"):
                pg.execute(
                    f"CREATE TEMP TABLE {table} (LIKE qintopia_environment.{table} INCLUDING DEFAULTS)"
                )
            for area, offset in ((FIRST, 1000), (THIRD, source.CRON_DELAY_MS + 3000)):
                pg.execute(
                    """INSERT INTO coverage (area,device_id,start_ms,end_ms,source,checked_at)
                           VALUES (%s,%s,%s,%s,'cloud',to_timestamp(%s/1000.0))""",
                    (area, area, DAY - B, DAY, DAY + offset),
                )
            for i, (origin, offset) in enumerate(
                (
                    ("cloud", 1000),
                    ("cloud", source.CRON_DELAY_MS + 6000),
                    ("csv:sha256:test", 0),
                )
            ):
                pg.execute(
                    """INSERT INTO observations (area,device_id,code,reported_ms,raw_value,value,unit,source,inserted_at)
                           VALUES (%s,%s,'temp_current',%s,230,23,'℃',%s,to_timestamp(%s/1000.0))""",
                    (FIRST, FIRST, DAY - 5000 + i, origin, DAY + offset),
                )
            got = source.read_batch(pg, DAY, mode="as_of")
            self.assertEqual(got[FIRST].as_of_ms, DAY + source.CRON_DELAY_MS + 4000)
            self.assertEqual(got[FIRST].rows, [(DAY - 5000, "temp_current", 23)])
            self.assertEqual(got[THIRD].status, "complete")
            self.assertEqual(len(source.read_batch(pg, DAY)[FIRST].rows), 3)

    def test_shadow_filters_real_sql_by_watermark_source_cadence_and_device(self):
        import psycopg

        # TEMP tables disappear at disconnect. They also isolate the fixed area labels
        # from archive data and from test workers sharing the same disposable database.
        with psycopg.connect(TEST_DSN) as pg:
            pg.execute(
                "CREATE TEMP TABLE observations (LIKE qintopia_environment.observations INCLUDING DEFAULTS)"
            )
            pg.execute(
                "CREATE TEMP TABLE coverage (LIKE qintopia_environment.coverage INCLUDING DEFAULTS)"
            )
            start = DAY - B
            for area, device in ((FIRST, "fire"), ("3楼活动区", "window")):
                pg.execute(
                    "INSERT INTO coverage (device_id,area,start_ms,end_ms,source) VALUES (%s,%s,%s,%s,'cloud')",
                    (device, area, start - 2_000, DAY - 1),
                )

            def point(device, area, ms, inserted, value, origin):
                pg.execute(
                    """INSERT INTO observations (device_id,area,code,reported_ms,raw_value,value,unit,source,inserted_at)
                               VALUES (%s,%s,'temp_current',%s,%s,%s,'℃',%s,to_timestamp(%s/1000.0))""",
                    (device, area, ms, value * 10, value, origin, inserted),
                )

            point("fire", FIRST, DAY - 3000, DAY + 4000, 23, "cloud")
            point("fire", FIRST, DAY - 2000, DAY + 4100, 35, "csv:sha256:test")
            point("old-device", FIRST, DAY - 1000, DAY + 4200, 38, "cloud")
            point("fire", FIRST, start + 1000, DAY + 4500, 37, "cloud")
            with patch.object(source, "now_ms", return_value=DAY + 20_000):
                opts = {"mode": "shadow", "devices": {FIRST: "fire", THIRD: "window"}}
                self.assertEqual(
                    source.read_batch(pg, DAY, **opts)[FIRST].status, "incomplete"
                )
                pg.execute("UPDATE coverage SET end_ms=%s", (DAY + 3000,))
                ready = source.read_batch(pg, DAY, **opts)
            self.assertEqual(ready[FIRST].rows, [(DAY - 3000, "temp_current", 23)])
            self.assertEqual(ready[THIRD].status, "complete")
            self.assertEqual(source.read_batch(pg, DAY)[FIRST].status, "ambiguous")
