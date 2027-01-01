"""Model-selected plans, independent of the wording and Hermes."""

import json
import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import Mock, patch

from test_reliability import load, ok

NOW = "2026-12-31T22:30:00+08:00"
TOMORROW = "2027-01-01"


def at(minutes):
    return (datetime.fromisoformat(NOW) + timedelta(minutes=minutes)).isoformat(timespec="minutes")


def hours(*offsets):
    return ok(
        hourly=[
            {
                "fxTime": at(m),
                "temp": -2,
                "text": "小雨" if m == 90 else "阴",
                "precip": 0.8 if m == 90 else 0,
                "pop": 65 if m == 90 else 0,
                "windSpeed": 8,
                "humidity": 62,
            }
            for m in offsets
        ]
    )


class Consultation(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.w = load()
        self.w._qintopia_weather_now_iso = lambda: NOW
        self.bundle = {
            "current": ok(now={"obsTime": NOW, "text": "阴", "temp": 0, "windSpeed": 14}),
            "minutely": ok(
                updateTime=NOW, minutely=[{"fxTime": at(i * 5), "precip": 0} for i in range(24)]
            ),
            "hourly": hours(-30, 30, 90, 150, 210),
            "weather_alert": ok(metadata={"zeroResult": True}),
            "air_quality": ok(now={"pubTime": NOW, "aqi": 45}),
        }
        self.primary = self.w._qweather_call_bundle = Mock(
            side_effect=lambda _, selected, __: {
                k: self.bundle[k] for k in selected if k in self.bundle
            }
        )
        self.backup = self.w._open_meteo_fallback = Mock(return_value={})

    def ask(self, **args):
        raw = self.w.handle_qintopia_weather_lookup(args)
        self.assertNotIn("居民原话", raw)
        return json.loads(raw)

    def test_semantic_choice_and_no_implicit_scenario_routing(self):
        for query in (
            "被窝和阳台哪边舒服，你只需告诉我外面几度",
            "居民原话 带伞 预警 热带气旋 北京",
        ):
            result = self.ask(query=query, datasets=["current"], metrics=["temperature"])
            self.assertTrue(result["success"], result)
            self.assertEqual(set(self.primary.call_args.args[1]), {"current"})
            self.assertEqual(result["current"]["temp_c"], "0")
            self.assertNotIn("wind_speed_kmh", result["current"])
            self.assertNotIn("morning_broadcast", result)
            self.assertNotIn("hourly", result)
        result = self.ask(query="那边呢", datasets=["air_quality", "warnings"])
        self.assertEqual(set(self.primary.call_args.args[1]), {"air_quality", "weather_alert"})
        self.assertEqual(result["air_quality"]["source_city"], "鄠邑区")
        self.assertEqual(result["warning_status"], "none")
        self.backup.assert_not_called()

    def test_cross_year_three_hours_and_separate_day_broadcast(self):
        result = self.ask(
            datasets=["hourly", "minutely"],
            hours=3,
            metrics=["precipitation_probability", "precipitation"],
        )
        self.assertEqual(result["window"]["end"], at(180))
        self.assertEqual([x["valid_at"] for x in result["hourly"]], [at(30), at(90), at(150)])
        self.assertEqual(result["hourly"][1]["precip_mm"], "0.8")
        self.assertEqual(result["coverage"]["hourly"]["status"], "complete")
        self.assertEqual(result["coverage"]["minutely"]["status"], "partial")
        self.assertEqual(result["status"], "partial")
        self.assertEqual(len(result["minutely"]), 24)
        self.assertEqual(self.primary.call_args.args[2], 4)
        self.backup.assert_not_called()
        legacy = self.ask(hours=3, intent="umbrella")
        self.assertEqual(legacy["daily_forecast"]["forecast_date"], "2026-12-31")
        self.assertNotIn(TOMORROW, json.dumps(legacy["daily_forecast"]))
        self.assertEqual(legacy["umbrella_windows"][0]["start"], at(90))
        self.assertEqual(legacy["window"]["end"], at(180))

    def test_minute_window_uses_only_asked_points_and_revises_time(self):
        answer = self.ask(datasets=["minutely"], start_time=at(0), end_time=at(30))
        self.assertEqual(
            [point["valid_at"] for point in answer["minutely"]], [at(i * 5) for i in range(6)]
        )
        self.assertEqual(answer["coverage"]["minutely"]["status"], "complete")
        self.assertEqual(answer["status"], "healthy")
        self.assertEqual(set(self.primary.call_args.args[1]), {"minutely"})
        late = self.ask(
            datasets=["hourly"],
            metrics=["wind", "temperature"],
            start_time=at(90),
            end_time=at(150),
        )
        self.assertEqual(len(late["hourly"]), 1)
        self.assertEqual(late["hourly"][0]["wind_speed_kmh"], "8")
        self.assertNotIn("precip_mm", late["hourly"][0])
        self.assertEqual(late["status"], "healthy")
        self.backup.assert_not_called()

    def test_partial_tomorrow_and_late_evening_evidence(self):
        self.bundle["hourly"] = hours(450, 510)
        plan = dict(
            datasets=["hourly"],
            metrics=["condition", "temperature"],
            start_time=at(90),
            end_time=at(1530),
        )
        result = self.ask(**plan)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["coverage"]["hourly"]["expected_points"], 24)
        self.assertEqual(result["coverage"]["hourly"]["available_points"], 2)
        self.assertEqual(self.primary.call_args.args[2], 26)
        self.backup.assert_called_once_with({"hourly"}, 2)
        self.bundle["hourly"] = hours(*range(90, 1530, 60))
        self.bundle["hourly"]["data"]["hourly"][-1]["text"] = "雷阵雨"
        result = self.ask(**plan)
        self.assertEqual(result["status"], "healthy")
        self.assertEqual(result["hourly"][-1]["valid_at"], at(1470))
        self.assertEqual(result["hourly"][-1]["text"], "雷阵雨")
        self.assertEqual(self.backup.call_count, 1)

    def test_degraded_window_only_fills_gaps_and_keeps_warning(self):
        self.bundle["hourly"] = hours(90)
        self.backup.return_value = {"hourly": hours(30, 90, 150)}
        self.backup.return_value["hourly"]["data"]["hourly"][1]["precip"] = 0
        result = self.ask(datasets=["hourly", "warnings"], metrics=["precipitation"], hours=3)
        self.assertEqual(result["status"], "degraded")
        self.assertEqual(result["primary_status"], "partial")
        self.assertEqual(result["warning_status"], "none")
        self.assertEqual(result["hourly"][1]["precip_mm"], "0.8")
        self.assertEqual(
            [p["source"] for p in result["hourly"]],
            ["open_meteo_fallback", "qweather", "open_meteo_fallback"],
        )
        self.assertEqual(result["coverage"]["hourly"]["status"], "complete")
        self.backup.assert_called_once_with({"hourly"}, 2)

    def test_irrelevant_readings_and_outside_points_are_not_success(self):
        self.bundle["current"] = ok(now={"obsTime": NOW, "humidity": 60})
        result = self.ask(datasets=["current"], metrics=["temperature"])
        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "unavailable")
        self.assertIsNone(result["current"])
        self.backup.return_value = {"hourly": hours(-30, 30)}
        result = self.ask(datasets=["hourly"], start_time=at(300), end_time=at(500))
        self.assertFalse(result["success"])
        self.assertEqual(result["hourly"], [])
        self.assertEqual(result["coverage"]["hourly"]["status"], "unknown")

    def test_incomplete_fields_cannot_mean_complete_coverage(self):
        del self.bundle["hourly"]["data"]["hourly"][2]["pop"]
        result = self.ask(
            datasets=["hourly"], metrics=["temperature", "precipitation_probability"], hours=3
        )
        self.assertEqual(result["status"], "partial")
        self.assertEqual(
            result["coverage"]["hourly"]["missing_metrics"], {"precipitation_probability": [at(90)]}
        )
        self.assertNotIn("precip_probability_pct", result["hourly"][1])

    def test_explicit_offset_and_partial_elapsed_time(self):
        answer = self.ask(
            datasets=["hourly"],
            metrics=["humidity"],
            start_time="2026-12-31T14:00Z",
            end_time="2026-12-31T16:00Z",
        )
        self.assertEqual(answer["window"]["start"], at(0))
        self.assertTrue(answer["window"]["past_excluded"])
        self.assertEqual(answer["window"]["end"], at(90))
        self.assertEqual([x["valid_at"] for x in answer["hourly"]], [at(30)])
        self.assertEqual(answer["status"], "partial")

    def test_invalid_selection_cannot_consume_quota(self):
        invalid = [
            {"location": "北京"},
            {"profile": "erhua"},
            {"api_host": "external.invalid"},
            {"datasets": ["typhoon"]},
            {"datasets": []},
            {"datasets": ["hourly", "hourly"]},
            {"datasets": "hourly"},
            {"datasets": [{}]},
            {"metrics": ["station"]},
            {"datasets": ["air_quality"], "metrics": ["temperature"]},
            {"datasets": ["minutely"], "metrics": ["temperature"]},
            {"datasets": ["current"], "hours": 2},
            {"start_time": at(0)},
            {"end_time": at(10)},
            {"start_time": at(-90), "end_time": at(-10)},
            {"start_time": at(10), "end_time": at(10)},
            {"start_time": at(50), "end_time": at(40)},
            {"start_time": at(0), "end_time": at(1531)},
            {"start_time": at(0)[:16], "end_time": at(60)},
            {"start_time": at(0), "end_time": at(60), "hours": 2},
            {"start_time": "2026-02-29T02:00+08:00", "end_time": at(45)},
            {"hours": False},
            {"hours": 0},
            {"hours": 25},
            {"hours": 3.2},
            {"hours": "3"},
            {"query": {}},
            {"intent": "history"},
            {"query": "x" * 2000},
        ]
        for opts in invalid:
            with self.subTest(opts=opts):
                self.assertFalse(self.ask(**{"datasets": ["hourly"], **opts})["success"])
        self.primary.assert_not_called()
        self.backup.assert_not_called()

    def test_warning_unknown_without_trend_and_no_secondary_query(self):
        self.bundle.pop("weather_alert")
        result = self.ask(datasets=["warnings"])
        self.assertFalse(result["success"])
        self.assertEqual(result["warning_status"], "unknown")
        self.assertEqual(set(self.primary.call_args.args[1]), {"weather_alert"})
        self.backup.assert_not_called()

    def test_partial_field_fallback_preserves_primary_and_marks_exact_supplement(self):
        del self.bundle["hourly"]["data"]["hourly"][2]["pop"]
        self.backup.return_value = {
            "hourly": ok(
                hourly=[
                    {"fxTime": at(90), "temp": 26, "pop": 40, "precip": 1},
                ]
            )
        }
        result = self.ask(
            datasets=["hourly"], metrics=["temperature", "precipitation_probability"], hours=3
        )
        self.assertEqual(result["status"], "degraded")
        self.assertEqual(result["primary_status"], "partial")
        point = result["hourly"][1]
        self.assertEqual(point["source"], "mixed")
        self.assertEqual(point["fallback_fields"], ["precip_probability_pct"])
        self.assertEqual((point["temp_c"], point["precip_probability_pct"]), ("-2", "40"))
        self.assertEqual(result["coverage"]["hourly"]["status"], "complete")

    def test_bad_values_and_default_hourly_coverage_are_conservative(self):
        self.bundle["hourly"] = ok(
            hourly=[
                {"fxTime": at(30), "temp": "NaN", "text": "阴", "humidity": 101, "precip": -1},
                {"fxTime": at(90), "temp": True, "precip": "Inf", "pop": 1000},
                {"fxTime": at(150), "temp": float("inf"), "humidity": 52},
            ]
        )
        result = self.ask(datasets=["hourly"], hours=3)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["coverage"]["hourly"]["missing_at"], [at(90)])
        self.assertEqual(
            result["coverage"]["hourly"]["missing_metrics"]["temperature"], [at(30), at(150)]
        )
        self.assertNotIn("NaN", json.dumps(result))

    def test_unavailable_future_minute_resolution_is_not_queried_or_substituted(self):
        result = self.ask(datasets=["minutely"], start_time=at(180), end_time=at(220))
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["coverage"]["minutely"]["available_points"], 0)
        self.primary.assert_not_called()
        self.backup.assert_not_called()

    def test_unavailable_measurement_is_not_a_zero_or_a_different_hour(self):
        self.bundle["current"] = ok(now={"obsTime": NOW, "humidity": "41"})
        self.backup.return_value = {
            "current": ok(now={"obsTime": at(-10), "temp": 0, "humidity": 60})
        }
        result = self.ask(datasets=["current"], metrics=["temperature"])
        self.assertEqual(result["status"], "degraded")
        self.assertEqual(result["primary_status"], "unavailable")
        self.assertEqual(result["current"]["temp_c"], "0")
        self.assertNotIn("humidity_pct", result["current"])
        self.assertEqual(result["components"]["current"]["source"], "open_meteo_fallback")

    def test_selected_minute_and_later_hourly_evidence_can_disagree(self):
        self.bundle["minutely"]["data"]["minutely"][1]["precip"] = "0.2"
        result = self.ask(datasets=["hourly", "minutely"], metrics=["precipitation"], hours=2)
        self.assertEqual(result["minutely"][1]["precip_mm"], "0.2")
        self.assertEqual(result["hourly"][0]["precip_mm"], "0")
        self.assertEqual(result["hourly"][1]["precip_mm"], "0.8")
        self.assertEqual(result["status"], "healthy")

    def test_no_nearby_sample_is_not_a_dry_forecast(self):
        result = self.ask(datasets=["hourly"], start_time=at(6), end_time=at(24))
        self.assertFalse(result["success"])
        self.assertEqual(result["coverage"]["hourly"]["status"], "unknown")
        self.primary.assert_not_called()
        self.backup.assert_not_called()
