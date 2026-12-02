import concurrent.futures
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import judge
import ledger
import source

T = 1_800_000_000_000  # 16:00 Beijing
B = source.BATCH_MS
FIRE, SUN = source.AREAS
QUIET = (1380, 420)
SKIP = {"choice": "略过", "area": None, "reason": "刚提过了。", "draft": ""}


def warm(tick):
    return {
        area: source.Batch(
            [
                (tick - 1000, "temp_current", temp),
                (tick - 2000, "humidity_value", humidity),
            ],
            device=area,
        )
        for area, temp, humidity in ((FIRE, 23, 40), (SUN, 25, 34))
    }


def mention(area):
    return {
        "choice": "值得招呼",
        "area": area,
        "reason": "另一处也有了新变化。",
        "draft": f"{area}这会儿好像挺适合窝着看书呀。",
    }


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "trial.sqlite"
        self.db = ledger.connect(self.path)
        self.addCleanup(self.db.close)

    def review(self, tick, batches, decide, mode="replay", db=None):
        return ledger.run_tick(
            db or self.db,
            "trial",
            tick,
            batches,
            quiet=QUIET,
            mode=mode,
            group_decide=decide,
        )

    def test_compares_both_once_then_only_selected_area_enters_cooldown(self):
        model = Mock(side_effect=[mention(SUN), mention(FIRE)])
        self.review(T, warm(T), model)
        self.review(T, warm(T), model)
        self.review(T + B, warm(T + B), model)
        self.assertEqual(model.call_count, 2)
        first, second = (call.args[0] for call in model.call_args_list)
        self.assertEqual(set(first["candidates"]), set(source.AREAS))
        self.assertEqual(first["areas"][FIRE]["humidity"]["latest"]["value"], 40)
        self.assertEqual(first["areas"][SUN]["temperature"]["latest"]["value"], 25)
        self.assertEqual(set(second["areas"]), set(source.AREAS))
        self.assertEqual(list(second["candidates"]), [FIRE])
        self.assertEqual(
            second["last_mentioned"],
            {"area": SUN, "tick": T, "draft": mention(SUN)["draft"]},
        )
        self.assertEqual(
            [r["decision"]["area"] for r in ledger.comparisons(self.db, "trial")],
            [SUN, FIRE],
        )

    def test_missing_metrics_have_independent_ages_and_uncertain_gaps(self):
        self.review(T, warm(T), lambda _: SKIP)
        expected = warm(T + B)
        expected[SUN] = source.Batch([], "incomplete")
        self.review(T + B, expected, lambda _: SKIP)
        bat = warm(T + 2 * B)
        bat[SUN] = source.Batch(
            [(T + 2 * B - 1000, "humidity_value", 42), (T + 2 * B, "temp_current", 50)],
            device=SUN,
        )
        seen = Mock(return_value=SKIP)
        self.review(T + 2 * B, bat, seen)
        ctx = seen.call_args.args[0]
        self.assertEqual(list(ctx["candidates"]), [FIRE])
        temp = ctx["areas"][SUN]["temperature"]
        hum = ctx["areas"][SUN]["humidity"]
        self.assertFalse(temp["reported_in_batch"])
        self.assertEqual(temp["latest"], {"reported_ms": T - 1000, "value": 25})
        self.assertEqual(
            temp["open_gap"],
            {"from_ms": T - 1000, "to_ms": T + 2 * B, "coverage_known": False},
        )
        self.assertEqual(hum["latest"]["value"], 42)
        self.assertFalse(hum["last_gap"]["coverage_known"])
        self.assertIsNone(hum["open_gap"])
        self.assertIsNone(ctx["last_mentioned"])

    def test_known_silence_and_replacement_do_not_carry_a_trend(self):
        for i in range(3):
            tick = T + i * B
            bat = warm(tick)
            if i == 1:
                bat[SUN] = source.Batch([], device=SUN)
            self.review(tick, bat, lambda _: SKIP)
        evidence = ledger.comparisons(self.db, "trial")[-1]["context"]["areas"][SUN]
        self.assertTrue(evidence["temperature"]["last_gap"]["coverage_known"])
        self.assertEqual(evidence["temperature"]["trend"]["start_ms"], T + 2 * B - 1000)
        bat = warm(T + 3 * B)
        bat[SUN] = source.Batch([], device="replacement")
        seen = Mock(return_value=SKIP)
        self.review(T + 3 * B, bat, seen)
        self.assertIsNone(seen.call_args.args[0]["areas"][SUN]["temperature"]["latest"])

    def test_retry_freezes_both_sides_and_ignores_later_feedback_and_coverage(self):
        bat = warm(T)
        bat[SUN] = source.Batch([], "incomplete")
        failing = Mock(side_effect=RuntimeError("unavailable"))
        with patch.object(source, "now_ms", return_value=T + 100):
            with self.assertRaises(RuntimeError):
                self.review(T, bat, failing, mode="shadow")
            ledger.add_feedback(
                self.db,
                "trial",
                FIRE,
                T,
                kind="candidate",
                fact="确认",
                note="后来才核实",
                known_at=T + 50,
            )
            succeeded = Mock(return_value=SKIP)
            with closing(ledger.connect(self.path)) as reopened:
                self.review(T, warm(T), succeeded, mode="shadow", db=reopened)
            self.assertEqual(succeeded.call_args, failing.call_args)
            self.assertEqual(succeeded.call_args.args[0]["feedback"], [])
            self.review(T, warm(T), Mock(side_effect=AssertionError), mode="shadow")
        self.assertEqual(ledger.comparisons(self.db, "trial")[0]["decision"], SKIP)

    def test_concurrent_workers_commit_one_choice_and_reject_stale_model_results(self):
        barrier = threading.Barrier(2)
        model = Mock(return_value=mention(FIRE))

        def worker():
            with closing(ledger.connect(self.path)) as db:
                barrier.wait(timeout=10)
                self.review(T, warm(T), model, db=db)

        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            for future in [pool.submit(worker), pool.submit(worker)]:
                future.result(timeout=15)
        model.assert_called_once()
        now = [T + B + 500]

        def slow(_):
            now[0] += B
            return mention(SUN)

        with patch.object(source, "now_ms", side_effect=lambda: now[0]):
            ledger.run_tick(
                self.db,
                "live",
                T + B,
                warm(T + B),
                quiet=QUIET,
                mode="shadow",
                group_decide=slow,
            )
        self.assertEqual(ledger.comparisons(self.db, "live")[0]["status"], "expired")
        self.assertIsNone(ledger.comparisons(self.db, "live")[0]["decision"])

    def test_observe_revisits_one_area_and_skip_leaves_no_destination(self):
        self.review(
            T,
            warm(T),
            lambda _: {
                "choice": "再观察",
                "area": FIRE,
                "draft": "",
                "reason": "再等一批。",
            },
        )
        model = Mock(return_value=SKIP)
        self.review(T + B, warm(T + B), model)
        ctx = model.call_args.args[0]
        self.assertEqual(ctx["candidates"][FIRE]["kind"], "observe")
        self.assertEqual(ctx["candidates"][SUN]["kind"], "aside")
        self.assertIsNone(ctx["last_mentioned"])
        self.assertIsNone(ledger.comparisons(self.db, "trial")[-1]["decision"]["area"])

    def test_old_completed_tick_survives_upgrade_and_draft_carries_forward(self):
        bat = warm(T)
        bat[SUN] = source.Batch([], device=SUN)
        old = {k: v for k, v in mention(FIRE).items() if k != "area"}
        ledger.run_tick(
            self.db, "trial", T, bat, quiet=QUIET, decide=lambda c, ctx: old
        )
        self.review(T, warm(T), Mock(side_effect=AssertionError))
        new = Mock(return_value=SKIP)
        self.review(T + B, warm(T + B), new)
        ctx = new.call_args.args[0]
        self.assertEqual(ctx["last_mentioned"]["area"], FIRE)
        self.assertEqual(list(ctx["candidates"]), [SUN])


class ResidentDraftTests(unittest.TestCase):
    def test_rejects_wrong_target_numeric_comfort_and_unconfirmed_fire(self):
        ctx = {"tick": T, "feedback": [], "candidates": {FIRE: {"temperature": 25}}}
        for draft in (
            "一楼壁炉边有25℃了。",
            "一楼的湿度四十二。",
            "一楼湿度有四成。",
            "一楼有百分之四十的湿度。",
            "一楼从二十三降到二十二。",
            "一楼现在二十四左右，听起来还不错。",
            "一楼壁炉的火烧得正旺。",
            "三楼晴窗山房倒是不错。",
        ):
            with self.subTest(draft=draft), self.assertRaises(ValueError):
                judge.validate_comparison(ctx, {**mention(FIRE), "draft": draft})
        for result in (
            mention(SUN),
            {**SKIP, "area": FIRE},
            {**SKIP, "choice": "再观察"},
        ):
            with self.assertRaises(ValueError):
                judge.validate_comparison(ctx, result)
        self.assertEqual(judge.validate_comparison(ctx, mention(FIRE)), mention(FIRE))
        self.assertEqual(judge.validate_comparison(ctx, SKIP), SKIP)
        counts = {
            **mention(FIRE),
            "draft": "一楼壁炉边好像刚好够我坐二十分钟，翻几页书。",
        }
        self.assertEqual(judge.validate_comparison(ctx, counts), counts)
