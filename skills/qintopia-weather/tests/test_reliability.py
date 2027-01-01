"""Offline weather acceptance. Keep time, permissions and all external effects explicit."""

import importlib.util
import json
import os
import sys
import unittest
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

ROOT = Path(__file__).resolve().parents[3]
NOW = "2026-12-26T07:00:00+08:00"


def load(path="skills/qintopia-weather/__init__.py"):
    spec = importlib.util.spec_from_file_location("weather_test", ROOT / path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {spec.name: module}):
        spec.loader.exec_module(module)
    return module


def ok(**data):
    return {"success": True, "data": data}


def current(**fields):
    return ok(now={"obsTime": NOW, "text": "晴", "temp": "0", **fields})


class Reliability(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.w = load()
        self.w._qintopia_weather_now_iso = lambda: NOW
        self.w.urlrequest = MagicMock()
        self.w.urlrequest.urlopen.side_effect = TimeoutError("never expose internal error")
        self.bundle = {}
        self.w._qweather_call_bundle = Mock(
            side_effect=lambda *_: {**self.bundle, "weather_alert": self.alert()}
        )
        self.alert = Mock(return_value={"success": False, "detail": "private marker"})

    def ask(self, **args):
        raw = self.w.handle_qintopia_weather_lookup(args)
        self.assertNotIn("private marker", raw)
        self.assertNotIn("internal error", raw)
        return json.loads(raw)

    def fallback(self, **data):
        self.w.urlrequest.urlopen.side_effect = None
        self.w.urlrequest.urlopen.return_value.__enter__.return_value.read.return_value = (
            json.dumps(data).encode()
        )

    def test_unavailable_when_alert_shape_invalid_and_fallback_times_out(self):
        self.alert.return_value = ok()
        result = self.ask(intent="current")
        self.assertFalse(result["success"])
        self.assertEqual(result["warning_status"], "unknown")
        self.assertEqual(result["status"], "unavailable")

    def test_interrupted_backup_preserves_valid_primary_evidence(self):
        self.w.urlrequest.urlopen.side_effect = IncompleteRead(b"private marker")
        self.bundle["current"] = current()
        result = self.ask(datasets=["current", "hourly"], hours=2)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["current"]["temp_c"], "0")
        self.assertEqual(result["components"]["hourly"]["fallback_reason"], "fallback_unavailable")
        self.assertNotIn("Open-Meteo", json.dumps(result))

    def test_origin_follows_evidence_without_copying_provider_instructions(self):
        self.alert.return_value = ok(
            metadata={"zeroResult": True, "attributions": ["private marker"]}
        )
        self.fallback(current={"time": NOW, "temperature_2m": 2})
        result = self.ask(datasets=["current", "warnings"])
        self.assertEqual(result["status"], "degraded")
        self.assertIn("Open-Meteo", str(result["components"]["current"]["attributions"]))
        warning_notes = result["components"]["warnings"]["attributions"]
        self.assertIn("https://developer.qweather.com/attribution.html", warning_notes)
        self.assertIn("官方", str(warning_notes))

    def test_mixed_data_preserves_active_warning_and_aqi(self):
        self.alert.return_value = ok(
            alerts=[
                {
                    "eventType": {"name": "大风"},
                    "color": {"code": "red"},
                    "messageType": {"code": "alert"},
                    "effectiveTime": NOW,
                }
            ]
        )
        self.bundle["air_quality"] = ok(now={"aqi": "51", "pubTime": NOW})
        self.fallback(current={"temperature_2m": 0, "time": "2026-12-26T06:45"})
        result = self.ask(intent="general")
        self.assertEqual(result["status"], "degraded")
        self.assertEqual(float(result["current"]["temp_c"]), 0)
        self.assertEqual(result["warning_status"], "present")
        self.assertEqual(result["air_quality"]["aqi"], "51")
        self.assertEqual(result["components"]["current"]["source"], "open_meteo_fallback")
        self.assertEqual(result["components"]["weather_alert"]["source"], "qweather")

    def test_stale_and_future_observations_never_substitute_for_current(self):
        for when in ("2026-12-23T03:00+08:00", "2026-12-26T17:00+08:00", "bad"):
            with self.subTest(when=when):
                self.bundle["current"] = current(obsTime=when)
                result = self.ask(intent="current")
                self.assertFalse(result["success"])
                self.assertIsNone(result["current"])

    def test_no_observation_claim_from_aqi_or_timestamps_only(self):
        self.bundle["air_quality"] = ok(now={"aqi": 45, "pubTime": NOW})
        self.bundle["hourly"] = ok(
            hourly=[{"fxTime": f"2026-12-26T{h}:00+08:00"} for h in range(11, 23)]
        )
        result = self.ask(intent="current")
        self.assertFalse(result["success"])
        self.assertNotEqual(result["daily_forecast"]["status"], "complete")
        self.assertNotIn("降水信号不明显", result.get("morning_broadcast", ""))
        brief = load("workflows/erhua-morning-brief/weather.py")
        self.assertIsNone(brief._from_capability_payload(self.ask(intent="general")))

    def test_alert_no_result_requires_evidence(self):
        for call, expected in [
            (ok(metadata={"zeroResult": True}), "none"),
            (ok(alerts=[]), "unknown"),
            (ok(metadata={"zeroResult": False}, alerts=[]), "unknown"),
            (ok(alerts="bad"), "unknown"),
            (ok(alerts=[{}]), "unknown"),
            (
                ok(
                    alerts=[{"eventType": {"name": "雷暴"}, "expireTime": "2026-12-26T06:00+08:00"}]
                ),
                "unknown",
            ),
            (
                ok(alerts=[{"eventType": {"name": "雷暴"}, "messageType": {"code": "cancel"}}]),
                "unknown",
            ),
        ]:
            with self.subTest(call=call):
                self.alert.return_value = call
                result = self.ask(intent="warning")
                self.assertEqual(result["warning_status"], expected)
                self.assertEqual(result["success"], expected == "none")
        self.w.urlrequest.urlopen.assert_not_called()

    def test_approved_location_only(self):
        for key, value in (
            ("QINTOPIA_WEATHER_LOCATION", "108.5666545,34.0261288"),
            ("QINTOPIA_WEATHER_LOCATION", "NaN,90"),
            ("QINTOPIA_WEATHER_LOCATION_NAME", "其他地点"),
            ("QINTOPIA_WEATHER_QWEATHER_CITY", "北京"),
        ):
            with patch.dict(os.environ, {key: value}):
                self.assertFalse(self.ask()["success"])
        self.assertFalse(self.ask(location="上海")["success"])
        self.w._qweather_call_bundle.assert_not_called()
        self.alert.assert_not_called()
        self.w.urlrequest.urlopen.assert_not_called()

    def test_partial_valid_zero_not_missing(self):
        self.bundle["current"] = current(temp=0, humidity=0)
        result = self.ask(intent="general")
        self.assertEqual(result["status"], "partial")
        self.assertEqual(float(result["current"]["temp_c"]), 0)
        self.assertEqual(result["warning_status"], "unknown")

    def test_fallback_with_no_actual_data_does_not_claim_success(self):
        self.fallback(hourly={"time": ["2026-12-26T08:00"]})
        result = self.ask()
        self.assertFalse(result["success"])
        self.assertEqual(result["status"], "unavailable")
        self.assertFalse(result.get("morning_broadcast"))

    def test_broadcast_and_brief_share_evidence_without_a_chat_grant(self):
        self.bundle["current"] = current()
        self.bundle["air_quality"] = ok(indexes=[{"code": "cn-mee", "aqi": 47}])
        self.alert.return_value = ok(metadata={"zeroResult": True})
        self.bundle["hourly"] = ok(
            hourly=[
                {
                    "fxTime": "2026-12-26T11:00+08:00",
                    "temp": 12,
                    "text": "晴",
                    "pop": 0,
                }
            ]
        )
        brief = load("workflows/erhua-morning-brief/weather.py")
        render = load("skills/qintopia-weather/scripts/qintopia-erhua-weather-broadcast.py")
        with patch.dict(os.environ, {"QINTOPIA_ERHUA_WEATHER_MOUNT": "0"}):
            raw = self.w.handle_qintopia_weather_lookup({"intent": "general", "hours": 24})
            info = brief._from_capability_payload(json.loads(raw))
            self.assertEqual(info.current_temp, 0)
            self.assertIsNone(info.temp_max)
            self.assertNotIn("最高", info.summary)
            self.assertEqual(info.summary.count("developer.qweather.com"), 1)
            self.assertNotIn("预警", info.summary)
            output = render.extract_morning_broadcast(raw)
            self.assertEqual(output.count("developer.qweather.com"), 1)
            self.assertIn("发布时间未提供", output)
            self.assertEqual(output, json.loads(raw)["morning_broadcast"])
            self.assertLessEqual(len(output.splitlines()), 8)
            self.assertIn("暂未确认", output)
        for invalid in ("NaN", "Inf", False):
            self.assertIsNone(
                brief._from_capability_payload(
                    {
                        "success": True,
                        "current": {"temp_c": invalid},
                        "daily_forecast": {"periods": []},
                    }
                )
            )

    def test_coverage_and_expiration_cannot_be_inferred_from_only_dates(self):
        self.bundle["hourly"] = ok(
            hourly=[
                {
                    "fxTime": f"2026-12-26T{hour}:00+08:00",
                    "temp": 5,
                }
                for hour in range(11, 23)
            ]
        )
        self.bundle["minutely"] = ok(
            updateTime="2026-12-25T07:00+08:00",
            minutely=[{"fxTime": "2026-12-26T07:05+08:00", "precip": 2}],
        )
        self.bundle["air_quality"] = ok(now={"pubTime": "2026-12-25T21:00+08:00", "aqi": 29})
        result = self.ask()
        self.assertEqual(result["daily_forecast"]["status"], "partial")
        self.assertEqual(result["umbrella_windows"], [])
        self.assertNotIn("降水信号不明显", result["morning_broadcast"])
        self.assertIsNone(result["air_quality"])

    def test_replaced_and_cancelled_alerts_do_not_survive_as_active(self):
        original = {"id": "a", "effectiveTime": NOW, "eventType": {"name": "暴雨"}}
        replacement = {
            **original,
            "id": "b",
            "messageType": {"code": "update", "supersedes": ["a"]},
        }
        self.alert.return_value = ok(alerts=[original, replacement])
        self.assertEqual([item["id"] for item in self.ask(intent="warning")["warnings"]], ["b"])
        self.alert.return_value = ok(
            alerts=[original, replacement, {"messageType": {"code": "cancel", "supersedes": ["b"]}}]
        )
        self.assertEqual(self.ask(intent="warning")["warning_status"], "unknown")
