"""Internal, fixed-endpoint QWeather adapter. No Hermes imports or tool registration."""

from __future__ import annotations

import gzip
import io
import json
import math
import os
import re
import stat
import subprocess
import sys
import time
from http.client import HTTPException
from pathlib import Path
from urllib import error, request
from urllib.parse import urlencode

LIMIT = 1_000_000
ROOT = Path(__file__).resolve().parent
REQUIRED = (
    "HEFENG_API_HOST",
    "HEFENG_DEVELOPER_ID",
    "HEFENG_PROJECT_ID",
    "HEFENG_KEY_ID",
    "HEFENG_PRIVATE_KEY_PATH",
)


class Unavailable(Exception):
    """Only these safe reason codes may cross the adapter boundary."""

    def __init__(self, reason, status=None):
        self.reason, self.status = reason, status
        super().__init__(reason)


def _sign(config):
    # Executed only in an isolated child. Never add third-party paths to Hermes.
    abi = f"cp{sys.version_info.major}{sys.version_info.minor}"
    vendor = ROOT / "vendor" / abi
    if not vendor.is_dir():
        raise Unavailable("dependency_missing")
    sys.path.insert(0, str(vendor))
    try:
        import jwt
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import load_pem_private_key
    except ModuleNotFoundError as exc:
        raise Unavailable(
            "dependency_missing" if exc.name == "jwt" else "dependency_import_failed"
        ) from None
    except (ImportError, OSError):
        raise Unavailable("dependency_import_failed") from None
    if config is None:
        # A clean-process probe exercises the actual backend without any credentials.
        key = Ed25519PrivateKey.generate()
        sample = jwt.encode({"sub": "offline"}, key, algorithm="EdDSA")
        jwt.decode(sample, key.public_key(), algorithms=["EdDSA"])
        return "ready"
    path = Path(config["HEFENG_PRIVATE_KEY_PATH"])
    if not path.is_absolute():
        raise Unavailable("credential_unavailable")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid not in {0, os.geteuid()}
            or info.st_mode & 0o077
            or info.st_size > 16384
        ):
            raise Unavailable("credential_unavailable")
        key = load_pem_private_key(stream.read(16385), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise Unavailable("credential_unavailable")
    now = int(time.time())
    return jwt.encode(
        {
            "iss": config["HEFENG_DEVELOPER_ID"],
            "sub": config["HEFENG_PROJECT_ID"],
            "iat": now - 30,
            "exp": now + 600,
        },
        key,
        algorithm="EdDSA",
        headers={"kid": config["HEFENG_KEY_ID"]},
    )


def _isolated(config, timeout=4):
    try:
        process = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(ROOT / "provider.py")],
            input=json.dumps(config),
            text=True,
            env={},
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=True,
        )
        reply = json.loads(process.stdout)
    except subprocess.TimeoutExpired:
        raise Unavailable("timeout") from None
    except (OSError, subprocess.SubprocessError, ValueError):
        raise Unavailable("dependency_import_failed") from None
    if not isinstance(reply, dict):
        raise Unavailable("dependency_import_failed")
    if reply.get("error") in (
        "credential_unavailable",
        "dependency_missing",
        "dependency_import_failed",
    ):
        raise Unavailable(reply["error"])
    if not isinstance(reply.get("result"), str) or not reply["result"]:
        raise Unavailable("dependency_import_failed")
    return reply["result"]


def config_from(env):
    values = {name: env.get(name, "").strip() for name in REQUIRED}
    if not all(values.values()):
        raise Unavailable("configuration_missing")
    if not re.fullmatch(r"[a-z0-9-]+\.qweatherapi\.com", values["HEFENG_API_HOST"]):
        raise Unavailable("invalid_host")
    return values


def check(env):
    report = {}
    for name, probe in (
        ("dependencies", lambda: _isolated(None)),
        ("configuration", lambda: config_from(env)),
    ):
        try:
            probe()
            report[name] = "ready"
        except Unavailable as exc:
            report[name] = exc.reason
    if set(report.values()) == {"ready"}:
        try:
            _isolated(config_from(env))
            report["signing"] = "ready"
        except Unavailable as exc:
            report["signing"] = exc.reason
    else:
        report["signing"] = "not_checked"
    return report


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise Unavailable("redirect_denied")


def _open(req, timeout):
    return request.build_opener(NoRedirect()).open(req, timeout=timeout)


def _get(url, headers, timeout):
    req = request.Request(url, headers={**headers, "Accept-Encoding": "gzip"})
    try:
        with _open(req, timeout=timeout) as response:
            body = response.read(LIMIT + 1)
            if len(body) > LIMIT:
                raise Unavailable("invalid_response")
            if response.headers.get("Content-Encoding", "").lower() == "gzip":
                with gzip.GzipFile(fileobj=io.BytesIO(body)) as compressed:
                    body = compressed.read(LIMIT + 1)
            if len(body) > LIMIT:
                raise Unavailable("invalid_response")
            data = json.loads(body)
            if not isinstance(data, dict):
                raise Unavailable("invalid_response")
            return data
    except error.HTTPError as exc:
        reason = {401: "authentication", 402: "quota", 403: "access_denied", 429: "rate_limit"}.get(
            exc.code, "http_error"
        )
        raise Unavailable(reason, exc.code) from None
    except TimeoutError:
        raise Unavailable("timeout") from None
    except (ValueError, EOFError, gzip.BadGzipFile, RecursionError, HTTPException):
        raise Unavailable("invalid_response") from None
    except OSError as exc:
        raise Unavailable(
            "timeout" if isinstance(getattr(exc, "reason", None), TimeoutError) else "network_error"
        ) from None


def number(value, low=None, high=None):
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(n) or (low is not None and n < low) or (high is not None and n > high):
        return None
    return n


def _obj(value):
    return value if isinstance(value, dict) else {}


def _unit(item, unit):
    if isinstance(item, dict) and item.get("unit") == unit:
        return number(item.get("value"))
    return None


def _scaled(value, factor):
    return round(value * factor, 2) if value is not None else None


def _weather(row, *, current=False):
    wind, rain = _obj(row.get("wind")), _obj(row.get("precipitation"))
    speed = _unit(wind.get("speed"), "m/s")
    return {
        ("obsTime" if current else "fxTime"): row.get("validTime" if current else "forecastTime"),
        "temp": _unit(row.get("temperature"), "°C"),
        "feelsLike": _unit(row.get("feelsLike"), "°C"),
        "text": _obj(row.get("condition")).get("text"),
        "humidity": _scaled(number(row.get("humidity"), 0, 1), 100),
        "windSpeed": _scaled(speed, 3.6),
        "windScale": number(wind.get("scale"), 0, 17),
        "windDir": _obj(wind.get("direction")).get("compass"),
        "precip": _unit(rain.get("amount"), "mm"),
        "pop": _scaled(number(rain.get("probability"), 0, 1), 100),
    }


def _point(lon, lat):
    lon, lat = number(lon, -180, 180), number(lat, -90, 90)
    if lon is None or lat is None:
        raise Unavailable("invalid_location")
    return f"{lat:.2f}/{lon:.2f}"


class Client:
    """One signed context per lookup. No mutable module-level credentials."""

    def __init__(self, env, timeout, location, region):
        self.location, self.region = location, region
        config = config_from(env)
        self.timeout = timeout
        self.host = "https://" + config["HEFENG_API_HOST"]
        self.headers = {"Authorization": "Bearer " + _isolated(config, min(timeout, 4))}
        self.deadline = time.monotonic() + timeout

    def get(self, path, **params):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise Unavailable("timeout")
        data = _get(self.host + path + "?" + urlencode(params), self.headers, remaining)
        code = str(data.get("code", "200"))
        if code != "200":
            raise Unavailable(
                {
                    "401": "authentication",
                    "402": "quota",
                    "403": "access_denied",
                    "429": "rate_limit",
                }.get(code, "invalid_response")
            )
        return data

    def call(self, name, args):
        if name == "get_air_quality":
            if args.get("city") != self.region:
                raise Unavailable("invalid_location")
            cities = self.get(
                "/geo/v2/city/lookup", location=self.region, adm="西安", range="cn", lang="zh"
            )
            candidates = cities.get("location")
            if not isinstance(candidates, list):
                raise Unavailable("invalid_location")
            area = next(
                (
                    c
                    for c in candidates
                    if isinstance(c, dict)
                    and c.get("name") in ("鄠邑", self.region)
                    and c.get("adm2") in ("西安", "西安市")
                ),
                None,
            )
            if not area:
                raise Unavailable("invalid_location")
            point = _point(area.get("lon"), area.get("lat"))
            return self.get("/airquality/v1/current/" + point, lang="zh")
        if args.get("location") != self.location:
            raise Unavailable("invalid_location")
        point = _point(*self.location.split(","))
        params = {"lang": "zh", "localTime": "true"}
        if name == "get_weather_now":
            return {
                "now": _weather(self.get("/weather/v1/current/" + point, **params), current=True)
            }
        if name == "get_hourly_weather":
            hours = args["hours"]
            if type(hours) is not int or not 1 <= hours <= 48:
                raise Unavailable("invalid_range")
            rows = self.get("/weather/v1/hourly/" + point, hours=hours, **params).get("hours")
            if not isinstance(rows, list):
                raise Unavailable("invalid_response")
            return {"hourly": [_weather(r) for r in rows[:hours] if isinstance(r, dict)]}
        if name == "get_minutely_5m":
            lat, lon = point.split("/")
            forecast = self.get("/v7/minutely/5m", location=f"{lon},{lat}", lang="zh")
            if not forecast.get("updateTime"):
                raise Unavailable("invalid_response")
            return forecast
        if name == "weather_alert":
            data = self.get("/weatheralert/v1/current/" + point, **params)
            if not data.get("alerts") and _obj(data.get("metadata")).get("zeroResult") is not True:
                raise Unavailable("invalid_response")
            return data
        raise Unavailable("not_allowed")


if __name__ == "__main__":
    try:
        value = json.load(sys.stdin)
        result = {"result": _sign(value)}
    except Unavailable as exc:
        result = {"error": exc.reason}
    except Exception:
        result = {"error": "credential_unavailable"}
    print(json.dumps(result))
