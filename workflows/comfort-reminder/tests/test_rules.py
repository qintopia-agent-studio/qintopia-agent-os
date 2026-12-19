import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rules import (
    BATCH,
    FIREPLACE,
    HOUR,
    MINUTE,
    SUNROOM,
    apply_decision,
    break_continuity,
    evaluate,
)

ORIGIN = (
    int(datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=8))).timestamp()) * 1000
)
DAY = (23 * 60, 7 * 60)


def point(minute, value, code="temp_current"):
    return (ORIGIN + round(minute * MINUTE), code, value)


def batch(state, area, minute, points):
    return evaluate(state, area, ORIGIN + minute * MINUTE, points, quiet=DAY, archive=True)


def decide(state, candidate, choice):
    apply_decision(
        state,
        candidate,
        {
            "choice": choice,
            "reason": "模拟判断",
            "draft": "一楼像是生起火了。" if choice == "值得招呼" else "",
        },
    )


class ComfortRules(unittest.TestCase):
    def test_sub_threshold_fire_followed_by_two_observations_and_one_hour_cooldown(
        self,
    ):
        state = {}
        first = batch(
            state,
            FIREPLACE,
            660,
            [point(646, 12.3), point(649, 12.6), point(654, 12.9)],
        )
        self.assertEqual(first["kind"], "warming")
        self.assertEqual(first["signal"]["start_ms"], point(646, 12.3)[0])
        decide(state, first, "再观察")
        again = batch(state, FIREPLACE, 675, [point(674, 13.5)])
        self.assertEqual(again["kind"], "observe")
        self.assertEqual(again["signal"], first["signal"])
        decide(state, again, "再观察")
        last = batch(state, FIREPLACE, 690, [point(683, 15.3)])
        self.assertEqual(last["temperature"], 15.3)
        decide(state, last, "值得招呼")
        # A persisted/restarted state still knows both the episode and last draft.
        state = json.loads(json.dumps(state))
        for minute in (705, 720, 735):
            self.assertIsNone(
                batch(state, FIREPLACE, minute, [point(minute - 1, 22.2)])
            )
        aside = batch(state, FIREPLACE, 750, [point(749, 22.0)])
        self.assertEqual(aside["kind"], "aside")
        self.assertEqual(aside["tick"] - aside["last_draft_tick"], HOUR)
        decide(state, aside, "略过")
        self.assertEqual(
            batch(state, FIREPLACE, 765, [point(764, 22.1)])["kind"], "aside"
        )

    def test_sunlight_requires_sustained_daytime_crossing_not_heat_alone(self):
        state = {}
        self.assertIsNone(
            batch(state, SUNROOM, 600, [point(589, 19.4), point(594, 20.0)])
        )
        sun = batch(
            state, SUNROOM, 615, [point(606, 20.5), point(607, 31.8, "humidity_value")]
        )
        self.assertEqual(
            (sun["kind"], sun["temperature"], sun["humidity"]), ("sun", 20.5, 31.8)
        )
        decide(state, sun, "略过")
        self.assertIsNone(
            batch(
                state,
                SUNROOM,
                630,
                [point(618, 19.8), point(624, 20.2), point(629, 20.5)],
            )
        )
        self.assertIsNone(batch({}, SUNROOM, 615, [point(611, 19.8), point(613, 20.7)]))
        self.assertIsNone(
            batch(
                {},
                SUNROOM,
                1050,
                [point(1036, 19.3), point(1040, 19.8), point(1045, 20.5)],
            )
        )
        # In the afternoon a sunlit hot probe can still offer a conversational aside.
        hot = batch(state, SUNROOM, 930, [point(928, 32.8)])
        self.assertEqual(
            (hot["kind"], hot["temperature"], hot["humidity"]), ("aside", 32.8, None)
        )

    def test_gaps_or_repeated_reports_or_future_samples_cannot_manufacture_rises(self):
        state = {}
        self.assertIsNone(
            batch(state, FIREPLACE, 600, [point(596, 12), point(602, 14)])
        )
        bursts = [
            point(621.0, 12.4),
            point(621.1, 12.8),
            point(621.2, 13),
            point(627, 13),
        ]
        self.assertIsNone(batch(state, FIREPLACE, 630, bursts))
        self.assertIsNone(
            batch(state, FIREPLACE, 645, [point(644, 53, "humidity_value")])
        )
        self.assertIsNone(batch(state, FIREPLACE, 660, [point(655, 14)]))
        self.assertIsNone(batch(state, FIREPLACE, 660, [point(656, 24)]))
        self.assertIsNone(batch(state, FIREPLACE, 675, [point(639, 25)]))
        bad = [point(682, 15), point(682, 20)]
        with self.assertRaisesRegex(ValueError, "冲突"):
            batch(state, FIREPLACE, 690, bad)

    def test_pending_expires_and_gap_breaks_pending_without_losing_last_draft(self):
        state = {}
        candidate = batch(
            state, FIREPLACE, 660, [point(647, 12), point(650, 12.3), point(655, 12.8)]
        )
        decide(state, candidate, "再观察")
        for minute in (675, 690):
            nxt = batch(state, FIREPLACE, minute, [point(minute - 5, 13.1)])
            self.assertEqual(nxt["kind"], "observe")
            decide(state, nxt, "再观察")
        self.assertIsNone(batch(state, FIREPLACE, 705, [point(704, 13.2)]))
        aside = batch(state, FIREPLACE, 720, [point(719, 22.1)])
        decide(state, aside, "值得招呼")
        state["pending"] = {"since": aside["tick"], "signal": None}
        break_continuity(state)
        self.assertNotIn("pending", state)
        self.assertEqual(state["last_draft_tick"], aside["tick"])
        self.assertIsNone(batch(state, FIREPLACE, 735, [point(734, 22.5)]))

    def test_deep_night_updates_state_without_a_delayed_invitation(self):
        state = {}
        self.assertIsNone(
            batch(
                state,
                FIREPLACE,
                390,
                [point(378, 12), point(381, 12.3), point(386, 12.6)],
            )
        )
        self.assertIsNone(
            batch(state, FIREPLACE, 405, [point(396, 13), point(401, 13.5)])
        )
        self.assertIsNone(
            batch(state, FIREPLACE, 420, [point(411, 14), point(418, 15)])
        )
        self.assertIsNone(batch(state, FIREPLACE, 435, [point(423, 15.8)]))

    def test_sustained_cooling_rearms_new_fireplace_episode(self):
        state = {}
        first = batch(
            state, FIREPLACE, 600, [point(588, 14), point(592, 14.3), point(596, 14.8)]
        )
        decide(state, first, "值得招呼")
        for minute, value in [
            (615, 15.1),
            (630, 15.0),
            (645, 14.4),
            (660, 13.5),
            (675, 12.8),
        ]:
            self.assertIsNone(
                batch(state, FIREPLACE, minute, [point(minute - 1, value)])
            )
        new = batch(
            state, FIREPLACE, 690, [point(677, 12.8), point(680, 13), point(688, 13.4)]
        )
        self.assertEqual(new["kind"], "warming")
        self.assertEqual(new["tick"] - state["last_draft_tick"], 6 * BATCH)
