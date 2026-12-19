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
BOTH = {"draft": "一楼壁炉区23℃，三楼晴窗山房窗边25℃，猫爪投哪边好呢？"}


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
        "draft": f"{area}窗边25℃，适合翻书。"
        if area == SUN
        else f"{area}23℃，适合翻书。",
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

    def test_double_first_then_double_repeat_use_isolated_replay_clock(self):
        model = Mock(side_effect=[BOTH, {"draft": "一楼壁炉区23℃，三楼晴窗山房窗边25℃，带本书来坐坐？"}])
        self.review(T, warm(T), model)
        self.review(T, warm(T), model)
        for i in range(1, 7):
            self.review(T + i * B, warm(T + i * B), model)
        self.assertEqual(model.call_count, 2)
        first, second = (call.args[0] for call in model.call_args_list)
        self.assertEqual(set(first["candidates"]), set(source.AREAS))
        self.assertEqual(first["areas"][FIRE]["humidity"]["latest"]["value"], 40)
        self.assertEqual(first["areas"][SUN]["temperature"]["latest"]["value"], 25)
        self.assertEqual(set(second["areas"]), set(source.AREAS))
        self.assertEqual(first["due"], {FIRE: "first", SUN: "first"})
        self.assertEqual(second["due"], {FIRE: "repeat", SUN: "repeat"})
        self.assertEqual(second["last_mentioned"]["draft"], BOTH["draft"])
        self.assertEqual(len(second["drafts"]), 1)
        self.assertEqual(len(ledger.comparisons(self.db, "trial")), 2)

    def test_missing_metrics_have_independent_ages_and_uncertain_gaps(self):
        initial = warm(T)
        initial[FIRE] = source.Batch([], device=FIRE)
        self.review(T, initial, lambda _: mention(SUN))
        expected = warm(T + B)
        expected[SUN] = source.Batch([], "incomplete")
        expected[FIRE] = source.Batch([], device=FIRE)
        self.review(T + B, expected, lambda _: SKIP)
        bat = warm(T + 2 * B)
        bat[SUN] = source.Batch(
            [(T + 2 * B - 1000, "humidity_value", 42), (T + 2 * B, "temp_current", 50)],
            device=SUN,
        )
        seen = Mock(return_value=mention(FIRE))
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
        self.assertEqual(ctx["last_mentioned"]["area"], SUN)

    def test_quote_permission_does_not_trigger_or_reuse_the_other_rooms_last_reading(
        self,
    ):
        bat = {
            FIRE: source.Batch([(T - 1000, "temp_current", 20)], device=FIRE),
            SUN: source.Batch([(T - 1000, "temp_current", 19.0)], device=SUN),
        }
        quiet = Mock(side_effect=AssertionError("报温门槛不能单独触发模型"))
        self.review(T, bat, quiet)
        quiet.assert_not_called()
        later = {
            FIRE: source.Batch([], device=FIRE),
            SUN: source.Batch([(T + B - 1000, "temp_current", 25.3)], device=SUN),
        }
        wrong = {**mention(FIRE), "draft": "一楼壁炉区有20.8度，我想去坐会儿。"}
        with self.assertRaisesRegex(ValueError, "候选"):
            self.review(T + B, later, lambda _: wrong)
        right = {**mention(SUN), "draft": "三楼晴窗山房窗边有25.3度，我想去看看山。"}
        self.review(T + B, later, lambda _: right)
        self.assertEqual(ledger.comparisons(self.db, "trial")[0]["decision"]["draft"], right["draft"])

    def test_known_silence_and_replacement_do_not_carry_a_trend(self):
        for i in range(3):
            tick = T + i * B
            bat = warm(tick)
            bat[FIRE] = source.Batch([], device=FIRE)
            if i == 1:
                bat[SUN] = source.Batch([], device=SUN)
            self.review(tick, bat, lambda _: mention(SUN))
        evidence = next(r["context"]["evidence"] for r in ledger.records(self.db, "trial", tick=T+2*B) if r["area"] == SUN)
        self.assertTrue(evidence["temperature"]["last_gap"]["coverage_known"])
        self.assertEqual(evidence["temperature"]["trend"]["start_ms"], T + 2 * B - 1000)
        bat = warm(T + 3 * B)
        bat[SUN] = source.Batch([], device="replacement")
        seen = Mock(return_value=mention(FIRE))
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
            succeeded = Mock(return_value=mention(FIRE))
            with closing(ledger.connect(self.path)) as reopened:
                self.review(T, warm(T), succeeded, mode="shadow", db=reopened)
            self.assertEqual(succeeded.call_args, failing.call_args)
            self.assertEqual(succeeded.call_args.args[0]["feedback"], [])
            self.review(T, warm(T), Mock(side_effect=AssertionError), mode="shadow")
        self.assertEqual(ledger.comparisons(self.db, "trial")[0]["decision"]["areas"], [FIRE])

    def test_concurrent_workers_commit_one_choice_and_reject_stale_model_results(self):
        barrier = threading.Barrier(2)
        model = Mock(return_value=BOTH)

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
            return BOTH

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

    def test_model_cannot_skip_or_select_one_area(self):
        for invalid in (SKIP, mention(FIRE), {"draft": mention(SUN)["draft"]}):
            with self.assertRaises(ValueError):
                self.review(T, warm(T), lambda _: invalid)
        self.assertIsNone(ledger.comparisons(self.db, "trial")[0]["decision"])
        self.review(T, warm(T), lambda _: BOTH)
        self.assertEqual(ledger.comparisons(self.db, "trial")[0]["decision"]["areas"], [FIRE, SUN])

    def test_old_completed_tick_survives_upgrade_and_draft_carries_forward(self):
        bat = warm(T)
        bat[SUN] = source.Batch([], device=SUN)
        old = {k: v for k, v in mention(FIRE).items() if k != "area"}
        ledger.run_tick(
            self.db, "trial", T, bat, quiet=QUIET, decide=lambda c, ctx: old
        )
        self.review(T, warm(T), Mock(side_effect=AssertionError))
        new = Mock(return_value=BOTH)
        self.review(T + B, warm(T + B), new)
        ctx = new.call_args.args[0]
        self.assertEqual(ctx["last_mentioned"]["area"], FIRE)
        self.assertEqual(list(ctx["candidates"]), [FIRE, SUN])


class ResidentDraftTests(unittest.TestCase):
    def test_current_comfort_range_requires_exact_temperature_including_endpoints(self):
        for area, reading, wording, permitted, required in (
            (FIRE, 20, "20度", False, False),
            (FIRE, 20.8, "二十点八度", True, True),
            (FIRE, 22, "22℃", True, True),
            (FIRE, 28, "28度", True, True),
            (FIRE, 30, "30℃", True, True),
            (SUN, 23.9, "23.9度", False, False),
            (SUN, 24, "二十四度", True, True),
            (SUN, 24.1, "２４．１℃", True, True),
            (SUN, 30, "30℃", True, True),
            (SUN, 30.1, "30.1℃", True, False),
        ):
            with self.subTest(area=area, reading=reading):
                ctx = {
                    "tick": T,
                    "feedback": [],
                    "candidates": {area: {"temperature": reading}},
                }
                place = area + ("窗边" if area == SUN else "")
                plain = {**mention(area), "draft": f"{place}适合窝着看书。"}
                numbered = {
                    **plain,
                    "draft": f"{place}的温度计有{wording}了，我倒想坐会儿。",
                }
                for decision, valid in ((plain, not required), (numbered, permitted)):
                    if valid:
                        self.assertEqual(
                            judge.validate_comparison(ctx, decision)["draft"], decision["draft"]
                        )
                    else:
                        with self.assertRaises(ValueError):
                            judge.validate_comparison(ctx, decision)

    def test_custom_range_overrides_default_and_window_location_is_required(self):
        ctx = {
            "tick": T,
            "feedback": [],
            "candidates": {SUN: {"temperature": 23, "cycle": {"low": 23, "high": 27}}},
        }
        draft = {
            **mention(SUN),
            "draft": "三楼晴窗山房窗边23℃，书带上，读不读都算有备而来。",
        }
        self.assertEqual(judge.validate_comparison(ctx, draft)["draft"], draft["draft"])
        for text in (
            draft["draft"].replace("窗边", ""),
            draft["draft"].replace("23℃", "24℃"),
            draft["draft"].replace("23℃", ""),
        ):
            with self.assertRaises(ValueError):
                judge.validate_comparison(ctx, {**draft, "draft": text})
        ctx["candidates"][SUN]["temperature"] = 28
        plain = {**draft, "draft": "三楼晴窗山房窗边刚刚回暖。"}
        self.assertEqual(judge.validate_comparison(ctx, plain)["draft"], plain["draft"])

    def test_signed_reading_uses_confirmed_custom_range(self):
        candidate = {"temperature": -0.5, "cycle": {"low": -1, "high": 1}}
        ctx = {"tick": T, "feedback": [], "candidates": {SUN: candidate}}
        draft = {**mention(SUN), "draft": "三楼晴窗山房窗边现在是−0.5℃。"}
        self.assertEqual(judge.validate_comparison(ctx, draft)["draft"], draft["draft"])

    def test_uses_selected_latest_temperature_even_when_both_rooms_qualify(self):
        ctx = {
            "tick": T,
            "feedback": [],
            "candidates": {
                FIRE: {"temperature": 20.8, "humidity": 41.5},
                SUN: {"temperature": 27.9},
            },
        }
        for area, text in (
            (FIRE, "一楼壁炉边有27.9℃了。"),
            (SUN, "三楼晴窗山房有20.8℃了。"),
            (FIRE, "一楼壁炉边已经20.8度了，湿度41.5%。"),
            (FIRE, "一楼湿度20.8度。"),
            (FIRE, "一楼壁炉边有−20.8℃。"),
            (FIRE, "一楼刚回升了20.8度。"),
            (FIRE, "一楼有20.8度的温差。"),
            (SUN, "三楼晴窗山房整间房都到27.9℃了。"),
            (SUN, "三楼晴窗山房人的体感有27.9度。"),
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                judge.validate_comparison(ctx, {**mention(area), "draft": text})

    def test_rejects_wrong_target_other_measurements_and_unconfirmed_fire(self):
        ctx = {"tick": T, "feedback": [], "candidates": {FIRE: {"temperature": 23}}}
        for draft in (
            "一楼壁炉边有26℃了。",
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
        self.assertEqual(judge.validate_comparison(ctx, mention(FIRE))["areas"], [FIRE])
        with self.assertRaises(ValueError):
            judge.validate_comparison(ctx, SKIP)
        counts = {
            **mention(FIRE),
            "draft": "一楼壁炉边23℃，刚好够我坐二十分钟，翻几页书。",
        }
        self.assertEqual(judge.validate_comparison(ctx, counts)["draft"], counts["draft"])
