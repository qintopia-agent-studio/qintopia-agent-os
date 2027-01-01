"""Exercise the real adapter and signed-request boundary without network access."""

import gzip
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch
from urllib import error

from test_reliability import NOW, ROOT, load


class Response(io.BytesIO):
    def __init__(self, body):
        self.headers = {"Content-Encoding": "gzip"}
        super().__init__(gzip.compress(json.dumps(body).encode()))


def stamp(minutes):
    return (datetime.fromisoformat(NOW) + timedelta(minutes=minutes)).isoformat()


class WeatherProvider(unittest.TestCase):
    def setUp(self):
        self.weather = load()
        self.weather._qintopia_weather_now_iso = lambda: NOW
        self.health = load("skills/qintopia-weather/scripts/health.py")
        self.provider = self.weather._adapter()
        self.weather._adapter = lambda: self.provider
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "HEFENG_API_HOST": "offline.qweatherapi.com",
                    "HEFENG_DEVELOPER_ID": "offline-issuer",
                    "HEFENG_PROJECT_ID": "offline-project",
                    "HEFENG_KEY_ID": "offline-id",
                    "HEFENG_PRIVATE_KEY_PATH": "/offline/no-credentials",
                },
                clear=True,
            )
        )
        self.provider._open = Mock(side_effect=AssertionError("unexpected request"))
        self.weather._open_meteo_fallback = Mock(side_effect=AssertionError("unexpected fallback"))

    def test_isolation_missing_internal_import_and_wrong_abi(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.provider.ROOT = Path(tmp)
            shutil.copy(ROOT / "mcp/weather-provider/provider.py", root)
            (root / "vendor" / "cp399").mkdir(parents=True)
            self.assertEqual(self.weather.readiness()["dependencies"], "dependency_missing")
            vendor = root / "vendor" / f"cp{sys.version_info.major}{sys.version_info.minor}"
            vendor.mkdir()
            (vendor / "jwt.py").write_text("import missing_offline_package\n")
            report = self.health.inspect(self.weather, True)
            self.assertEqual(report["checks"]["dependencies"], "dependency_import_failed")
            self.assertFalse(report["ready"])
            self.assertEqual(report["primary_status"], "not_probed")
        self.provider._open.assert_not_called()

    def test_clean_process_check_does_not_sign_with_deployed_credentials(self):
        self.provider._isolated = Mock(return_value="ready")
        report = self.health.inspect(self.weather, dependencies_only=True)
        self.assertEqual(report["checks"], {"dependencies": "ready"})
        self.assertEqual(report["primary_status"], "not_probed")
        self.provider._isolated.assert_called_once_with(None)
        self.provider._open.assert_not_called()

    def test_readiness_never_queries_and_host_cannot_redirect(self):
        self.provider._isolated = Mock(return_value="offline-token")
        self.assertTrue(self.health.inspect(self.weather)["ready"])
        for host in ("other.test", "test.qweatherapi.com/redirect", "http://test.qweatherapi.com"):
            with patch.dict(os.environ, {"HEFENG_API_HOST": host}):
                self.assertEqual(self.weather.readiness()["configuration"], "invalid_host")
        with self.assertRaisesRegex(self.provider.Unavailable, "redirect_denied"):
            self.provider.NoRedirect().redirect_request(None, None, 301, "", {}, "")
        self.provider._open.assert_not_called()

    def test_rejected_calls_and_invalid_responses_are_safe(self):
        self.provider._isolated = Mock(return_value="offline-token")
        for code, reason in [
            (401, "authentication"),
            (403, "access_denied"),
            (402, "quota"),
            (429, "rate_limit"),
        ]:
            with self.subTest(code=code):
                self.provider._open.side_effect = error.HTTPError(
                    "offline", code, "sensitive", {}, None
                )
                result = self.health.inspect(self.weather, True)
                self.assertEqual(result["primary_status"], "unavailable")
                self.assertEqual(
                    {item["reason"] for item in result["components"].values()}, {reason}
                )
                self.assertNotIn("sensitive", json.dumps(result))
                self.assertNotIn("offline", json.dumps(result))
        for body in (
            [],
            None,
            {"alerts": []},
            {"alerts": "unknown"},
            {"metadata": {"zeroResult": "true"}},
        ):
            self.provider._open.side_effect = lambda *_, body=body, **kwargs: Response(body)
            result = self.weather.probe_primary()
            self.assertEqual(result["components"]["weather_alert"]["status"], "unavailable")
        self.weather._open_meteo_fallback.assert_not_called()

    def test_five_primary_datasets_normalized_and_redacted(self):
        self.provider._isolated = Mock(return_value="offline-token")
        weather = {
            "temperature": {"value": 2.5, "unit": "°C"},
            "condition": {"text": "多云"},
            "humidity": 0.63,
            "wind": {"speed": {"value": 2, "unit": "m/s"}},
            "precipitation": {"amount": {"value": 0, "unit": "mm"}, "probability": 0.28},
        }
        responses = {
            "/weather/v1/current/34.03/108.57": {"validTime": NOW, **weather},
            "/weather/v1/hourly/34.03/108.57": {
                "hours": [{"forecastTime": stamp(i * 60), **weather} for i in range(24)]
            },
            "/v7/minutely/5m": {
                "updateTime": NOW,
                "minutely": [{"fxTime": stamp(i * 5), "precip": "0"} for i in range(24)],
            },
            "/weatheralert/v1/current/34.03/108.57": {"metadata": {"zeroResult": True}},
            "/geo/v2/city/lookup": {
                "location": [{"name": "鄠邑区", "adm2": "西安", "lat": "34.10", "lon": "108.61"}]
            },
            "/airquality/v1/current/34.10/108.61": {
                "pubTime": NOW,
                "indexes": [{"code": "us-epa", "aqi": 47}, {"code": "cn-mee", "aqi": 53}],
            },
        }

        def respond(req, timeout):
            self.assertTrue(0 < timeout <= 12)
            self.assertEqual(req.host, "offline.qweatherapi.com")
            self.assertEqual(req.get_header("Authorization"), "Bearer offline-token")
            return Response(responses[req.selector.split("?")[0]])

        self.provider._open.side_effect = respond
        report = self.health.inspect(self.weather, True)
        self.assertEqual(report["primary_status"], "healthy", report)
        self.assertEqual(self.provider._open.call_count, 6)
        self.assertEqual(report["components"]["minutely"]["points"], 24)
        self.assertNotIn("多云", json.dumps(report, ensure_ascii=False))
        self.assertNotIn("offline", json.dumps(report))
        self.provider._isolated.reset_mock()
        result = json.loads(self.weather.handle_qintopia_weather_lookup({}))
        self.provider._isolated.assert_called_once()
        self.assertEqual(result["status"], "healthy")
        self.assertEqual(result["current"]["wind_speed_kmh"], "7.2")
        self.assertEqual(result["current"]["humidity_pct"], "63")
        self.assertEqual(result["air_quality"]["aqi"], "53")
        self.assertEqual(result["warning_status"], "none")
        self.assertEqual(result["daily_forecast"]["periods"][0]["max_precip_probability_pct"], 28)
        responses["/airquality/v1/current/34.10/108.61"].pop("pubTime")
        self.assertEqual(self.weather.probe_primary()["primary_status"], "partial")

    def test_registered_tool_reaches_only_selected_http_endpoint(self):
        os.environ["QINTOPIA_PROFILE_ID"] = "erhua"
        with tempfile.TemporaryDirectory() as root:
            permission = Path(root) / "weather"
            permission.write_text("enabled")
            permission.chmod(0o600)
            os.environ["QINTOPIA_ERHUA_WEATHER_ACCESS_FILE"] = str(permission)
            plugin = load("skills/qintopia-tools/variants/erhua/__init__.py")
            ctx = Mock()
            plugin.register(ctx)
            (tool,) = (
                call.kwargs
                for call in ctx.register_tool.call_args_list
                if call.kwargs["name"] == "qintopia_weather_lookup"
            )
            self.assertTrue(tool["check_fn"]())
            self.assertIn("datasets", tool["schema"]["parameters"]["properties"])
            core = plugin._qintopia_weather_plugin()
            core._qintopia_weather_now_iso = lambda: NOW
            core._adapter = lambda: self.provider
            core._open_meteo_fallback = self.weather._open_meteo_fallback
            self.provider._isolated = Mock(return_value="offline-token")
            self.provider._open.side_effect = lambda *args, **kwargs: Response(
                {
                    "validTime": NOW,
                    "temperature": {"value": 0, "unit": "°C"},
                    "condition": {"text": "多云"},
                }
            )
            args = {
                "query": "居民原话 不出门，只关心现在几度",
                "datasets": ["current"],
                "metrics": ["temperature"],
            }
            raw = tool["handler"](args)
            self.assertNotIn("居民原话", raw)
            result = json.loads(raw)
            self.assertEqual(result["status"], "healthy", result)
            self.assertEqual(result["current"]["temp_c"], "0")
            self.provider._open.assert_called_once()
            req = self.provider._open.call_args.args[0]
            self.assertEqual(
                req.full_url,
                "https://offline.qweatherapi.com/weather/v1/current/34.03/108.57?lang=zh&localTime=true",
            )
            self.assertIsNone(req.data)
            permission.write_text("revoked")
            self.assertFalse(json.loads(tool["handler"](args))["authorized"])
            self.provider._open.assert_called_once()
