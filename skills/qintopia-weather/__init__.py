"""Fixed-location Qintopia weather capability.

This package owns the implementation behind ``qintopia_weather_lookup``. It is
intentionally narrow: Qintopia fixed coordinates only, QWeather allowlisted calls, and
Open-Meteo as a degraded fallback.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import re
import uuid
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta
from http.client import HTTPException
from pathlib import Path
from typing import Any
from urllib import request as urlrequest
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

DEFAULT_QINTOPIA_WEATHER_LOCATION = "108.5676333,34.0255444"
DEFAULT_QINTOPIA_WEATHER_LOCATION_NAME = "秦托邦·栗峪口"
DEFAULT_QINTOPIA_WEATHER_QWEATHER_CITY = "鄠邑区"
DEFAULT_QINTOPIA_WEATHER_MCP_TIMEOUT_SECONDS = 12
DEFAULT_OPEN_METEO_TIMEOUT_SECONDS = 8
QINTOPIA_WEATHER_TOOL = "qintopia_weather_lookup"
QWEATHER_ALLOWED_MCP_TOOLS = {
    "get_weather_now",
    "get_hourly_weather",
    "get_minutely_5m",
    "get_air_quality",
}
QWEATHER_FORBIDDEN_TOOL_PATTERNS = {
    "cyclone",
    "typhoon",
    "tropical",
    "storm_track",
    "ocean",
    "marine",
    "tide",
    "tidal",
    "ocean_current",
    "tidal_current",
    "wave",
    "seawater",
    "solar",
    "radiation",
    "poi",
    "station",
    "台风",
    "热带气旋",
    "海洋",
    "潮汐",
    "潮流",
    "浪高",
    "海温",
    "太阳辐射",
    "兴趣点",
    "监测站",
}
ASIA_SHANGHAI = ZoneInfo("Asia/Shanghai")
DAILY_FORECAST_PERIODS = (
    ("midday", "中午", 11, 13),
    ("afternoon", "下午", 14, 17),
    ("evening", "晚上", 18, 22),
)


def _load(name, path):
    # The same files are loaded by path in the gateway and the brief.
    spec = importlib.util.spec_from_file_location(name, path)
    if not spec or not spec.loader:
        raise ImportError(name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


query = _load("qintopia_weather_query", Path(__file__).resolve().with_name("query.py"))


QINTOPIA_WEATHER_LOOKUP_SCHEMA = {
    "description": (
        "仅查秦托邦·栗峪口。根据对话目标自主组合 datasets、metrics 及预报时段，按需要补查。"
        "今天和明天按上海时间。实况、预警和鄠邑区 AQI 只描述当前。"
        "依照 components 来源、coverage 缺口和有效时间回答，附引用分项的 attributions，注明降级及不确定性。"
        "预警仅 none 可说暂无。用有依据的建议回答，不照搬早播，不猜测缺测值。"
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "datasets": {
                "type": "array",
                "minItems": 1,
                "maxItems": len(query.DATASETS),
                "uniqueItems": True,
                "items": {"type": "string", "enum": list(query.DATASETS)},
                "description": "按需选择实况 current、逐小时 hourly、近两小时五分钟降水 minutely、官方预警 warnings、鄠邑区 air_quality。",
            },
            "metrics": {
                "type": "array",
                "minItems": 1,
                "maxItems": len(query.METRICS),
                "uniqueItems": True,
                "items": {"type": "string", "enum": list(query.METRICS)},
                "description": "按需精简实况与预报字段。minutely 仅支持 precipitation。降水概率仅 hourly 提供。省略可看所选数据集全部实有字段。",
            },
            "start_time": {
                "type": "string",
                "description": "预报区间起点，与 end_time 成对，含时区，例如 2026-12-27T14:30+08:00。已过部分不补造。",
            },
            "end_time": {
                "type": "string",
                "description": "预报区间终点，不含此时刻。最晚到后天 00:00。与 hours 二选一。",
            },
            "query": {
                "type": "string",
                "maxLength": 1200,
                "description": "兼容旧调用。无需传原话，此字段不解析、不发给供应商。",
            },
            "intent": {
                "type": "string",
                "enum": [
                    "current",
                    "umbrella",
                    "thunderstorm",
                    "warning",
                    "air_quality",
                    "general",
                ],
                "description": "仅供旧调用兼容。新查询用 datasets 自由组合，无需选择固定场景。",
            },
            "hours": {
                "type": "integer",
                "minimum": 1,
                "maximum": 24,
                "description": "从现在滚动的预报小时数，可跨日。含 hourly 默认 24，仅 minutely 默认 2。",
            },
        },
        "additionalProperties": False,
    },
}


def _json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def _clean_text(value: Any, *, max_len: int = 1200) -> str:
    cleaned = re.sub(r"\s+", " ", str(value if value is not None else "")).strip()
    return cleaned[:max_len]


def _qintopia_weather_mcp_timeout() -> float:
    try:
        raw = float(
            os.environ.get("QINTOPIA_WEATHER_MCP_TIMEOUT_SECONDS")
            or DEFAULT_QINTOPIA_WEATHER_MCP_TIMEOUT_SECONDS
        )
    except (TypeError, ValueError):
        raw = DEFAULT_QINTOPIA_WEATHER_MCP_TIMEOUT_SECONDS
    return min(max(raw, 2.0), 30.0) if math.isfinite(raw) else 12.0


def _qintopia_weather_now_iso() -> str:
    return datetime.now(ASIA_SHANGHAI).isoformat(timespec="seconds")


def _shanghai_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not 16 <= len(value) <= 40 or value[10] != "T":
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=ASIA_SHANGHAI)
        return parsed.astimezone(ASIA_SHANGHAI)
    except (ValueError, OverflowError):
        return None


def _forecast_date() -> str:
    current = _shanghai_datetime(_qintopia_weather_now_iso())
    if current is None:
        current = datetime.now(ASIA_SHANGHAI)
    return current.date().isoformat()


def _to_int(value: Any) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _qweather_forbidden_tool_names(tool_names: list[str]) -> list[str]:
    forbidden = []
    for name in tool_names:
        lowered = name.lower()
        if any(
            pattern in lowered or pattern in name for pattern in QWEATHER_FORBIDDEN_TOOL_PATTERNS
        ):
            forbidden.append(name)
    return sorted(set(forbidden))


def _adapter():
    path = Path(__file__).resolve().parents[2] / "mcp" / "weather-provider" / "provider.py"
    return _load("qintopia_weather_provider", path)


def _reason(exc):
    return getattr(exc, "reason", "adapter_unavailable")


def _provider_call(client, tool, arguments):
    if tool not in QWEATHER_ALLOWED_MCP_TOOLS and tool != "weather_alert":
        return {"success": False, "error": "not_allowed"}
    try:
        return {"success": True, "data": client.call(tool, arguments)}
    except Exception as exc:
        result = {"success": False, "error": _reason(exc)}
        if tool == "weather_alert":
            result["source"] = "weatheralert_v1"
        if isinstance(getattr(exc, "status", None), int):
            result["status"] = exc.status
        return result


def _qweather_call_bundle(location, datasets, hours):
    calls = {
        "current": ("get_weather_now", {"location": location}),
        "hourly": ("get_hourly_weather", {"location": location, "hours": hours}),
        "minutely": ("get_minutely_5m", {"location": location}),
        "air_quality": ("get_air_quality", {"city": DEFAULT_QINTOPIA_WEATHER_QWEATHER_CITY}),
        "weather_alert": ("weather_alert", {"location": location}),
    }
    timeout = _qintopia_weather_mcp_timeout()
    try:
        client = _adapter().Client(
            os.environ, timeout, location, DEFAULT_QINTOPIA_WEATHER_QWEATHER_CITY
        )
    except Exception as exc:
        return {name: {"success": False, "error": _reason(exc)} for name in datasets}
    pool = ThreadPoolExecutor(max_workers=len(datasets))
    try:
        pending = {name: pool.submit(_provider_call, client, *calls[name]) for name in datasets}
        done, _ = wait(pending.values(), timeout=timeout)
        return {
            name: job.result() if job in done else {"success": False, "error": "timeout"}
            for name, job in pending.items()
        }
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _location_valid():
    for name, expected in (
        ("QINTOPIA_WEATHER_LOCATION", DEFAULT_QINTOPIA_WEATHER_LOCATION),
        ("QINTOPIA_WEATHER_LOCATION_NAME", DEFAULT_QINTOPIA_WEATHER_LOCATION_NAME),
        ("QINTOPIA_WEATHER_QWEATHER_CITY", DEFAULT_QINTOPIA_WEATHER_QWEATHER_CITY),
    ):
        if os.environ.get(name, expected).strip() != expected:
            return False
    return True


def readiness(*, dependencies_only=False):
    try:
        result = _adapter().check({} if dependencies_only else os.environ)
    except Exception:
        result = {"dependencies": "adapter_unavailable"}
    if dependencies_only:
        return {"dependencies": result["dependencies"]}
    result["location"] = "ready" if _location_valid() else "location_mismatch"
    return result


def _qweather_rainy_hour(hour: dict[str, Any]) -> bool:
    text = _clean_text(hour.get("text"), max_len=80)
    try:
        pop = int(float(hour.get("pop") or 0))
    except (TypeError, ValueError):
        pop = 0
    try:
        precip = float(hour.get("precip") or 0)
    except (TypeError, ValueError):
        precip = 0.0
    return bool(re.search(r"雨|雷|阵雨|降水", text)) or pop >= 40 or precip >= 0.1


def _qweather_thunder_hour(hour: dict[str, Any]) -> bool:
    text = _clean_text(hour.get("text"), max_len=80)
    return bool(re.search(r"雷|雷阵雨|雷暴", text))


def _qweather_precip_minute(item: dict[str, Any]) -> bool:
    try:
        return float(item.get("precip") or 0) > 0
    except (TypeError, ValueError):
        return False


def _time_windows(
    items: list[dict[str, Any]],
    predicate,
    time_key: str,
    *,
    max_windows: int = 6,
    step_minutes: int = 60,
) -> list[dict[str, str]]:
    windows = []
    start = ""
    end = ""
    for item in items:
        when = _clean_text(item.get(time_key), max_len=40)
        if not when:
            continue
        if start and _shanghai_datetime(when) - _shanghai_datetime(end) > timedelta(
            minutes=step_minutes
        ):
            windows.append({"start": start, "end": end})
            start = end = ""
        if predicate(item):
            if not start:
                start = when
            end = when
        elif start:
            windows.append({"start": start, "end": end})
            start = ""
            end = ""
    if start:
        windows.append({"start": start, "end": end})
    return windows[:max_windows]


def _window_reason(
    items: list[dict[str, Any]], start: str, end: str, predicate, default: str
) -> str:
    weather_texts = []
    max_pop = 0
    max_precip = 0.0
    for item in items:
        when = _clean_text(item.get("fxTime") or item.get("time"), max_len=40)
        if not when or when < start or when > end or not predicate(item):
            continue
        text = _clean_text(item.get("text"), max_len=40)
        try:
            pop = int(float(item.get("pop") or 0))
        except (TypeError, ValueError):
            pop = 0
        try:
            precip = float(item.get("precip") or item.get("precipitation") or 0)
        except (TypeError, ValueError):
            precip = 0.0
        if text and re.search(r"雨|雪|雷|雹|降水", text):
            weather_texts.append(text)
        if pop:
            max_pop = max(max_pop, pop)
        if precip:
            max_precip = max(max_precip, precip)
    reasons = list(dict.fromkeys(weather_texts))[:1]
    if max_pop:
        reasons.append(f"降水概率最高{max_pop}%")
    if max_precip:
        reasons.append(f"降水最高{max_precip:g}mm")
    if not reasons:
        return default
    return "、".join(reasons[:3])


def _annotate_windows(
    windows: list[dict[str, str]],
    items: list[dict[str, Any]],
    predicate,
    default_reason: str,
) -> list[dict[str, str]]:
    annotated = []
    for window in windows:
        start = _clean_text(window.get("start"), max_len=40)
        end = _clean_text(window.get("end"), max_len=40)
        annotated.append(
            {
                "start": start,
                "end": end,
                "reason": _window_reason(items, start, end, predicate, default_reason),
            }
        )
    return annotated


def _qweather_current(now: Any) -> dict[str, Any] | None:
    if not isinstance(now, dict):
        return None
    return {
        "obs_time": _clean_text(now.get("obsTime"), max_len=40),
        "text": _clean_text(now.get("text"), max_len=80),
        "temp_c": _clean_text(now.get("temp"), max_len=20),
        "feels_like_c": _clean_text(now.get("feelsLike"), max_len=20),
        "humidity_pct": _clean_text(now.get("humidity"), max_len=20),
        "wind_dir": _clean_text(now.get("windDir"), max_len=40),
        "wind_scale": _clean_text(now.get("windScale"), max_len=20),
        "wind_speed_kmh": _clean_text(now.get("windSpeed"), max_len=20),
        "precip_mm": _clean_text(now.get("precip"), max_len=20),
    }


def _warning_level_code(level: Any) -> str:
    text = _clean_text(level, max_len=40)
    lowered = text.lower()
    if "red" in lowered or "红" in text:
        return "red"
    if "orange" in lowered or "橙" in text:
        return "orange"
    if "yellow" in lowered or "黄" in text:
        return "yellow"
    if "blue" in lowered or "蓝" in text:
        return "blue"
    return "unknown"


def _warning_level_copy(level: Any) -> str:
    return {
        "red": "红色",
        "orange": "橙色",
        "yellow": "黄色",
        "blue": "蓝色",
    }.get(_warning_level_code(level), "未标注级别")


def _qweather_weather_alerts(data: Any) -> list[dict[str, str]]:
    if not isinstance(data, dict):
        return []
    alerts = data.get("alerts")
    if not isinstance(alerts, list):
        return []
    warnings = []
    for item in alerts:
        if not isinstance(item, dict):
            continue
        event_type = item.get("eventType") if isinstance(item.get("eventType"), dict) else {}
        color = item.get("color") if isinstance(item.get("color"), dict) else {}
        message_type = item.get("messageType") if isinstance(item.get("messageType"), dict) else {}
        warnings.append(
            {
                "id": _clean_text(item.get("id"), max_len=80),
                "sender": _clean_text(item.get("senderName"), max_len=120),
                "type": _clean_text(event_type.get("name"), max_len=80),
                "type_code": _clean_text(event_type.get("code"), max_len=40),
                "level": _clean_text(color.get("code") or item.get("severity"), max_len=40),
                "status": _clean_text(message_type.get("code"), max_len=40),
                "start_time": _clean_text(
                    item.get("effectiveTime") or item.get("issuedTime"), max_len=40
                ),
                "expire_time": _clean_text(item.get("expireTime"), max_len=40),
            }
        )
    level_priority = {"red": 0, "orange": 1, "yellow": 2, "blue": 3, "unknown": 4}
    return sorted(
        warnings,
        key=lambda item: level_priority.get(_warning_level_code(item.get("level")), 4),
    )


def _weather_window_time_label(value: str) -> str:
    text = _clean_text(value, max_len=40)
    if not text:
        return ""
    match = re.search(r"T(\d{2}:\d{2})", text)
    if match:
        return match.group(1)
    match = re.search(r"\b(\d{2}:\d{2})\b", text)
    if match:
        return match.group(1)
    return text


def _weather_window_copy(windows: list[dict[str, str]], empty: str) -> str:
    if not windows:
        return empty
    parts = []
    for window in windows[:3]:
        start = _weather_window_time_label(window.get("start", ""))
        end = _weather_window_time_label(window.get("end", ""))
        reason = _clean_text(window.get("reason"), max_len=80)
        if start and end and start != end:
            label = f"{start}-{end}"
        else:
            label = start or end
        if reason:
            parts.append(f"{label} {reason}" if label else reason)
        elif label:
            parts.append(label)
    if not parts:
        return empty
    return "；".join(parts)


def _unique_join(values: list[str], separator: str = "转") -> str | None:
    deduped: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = _clean_text(value, max_len=80)
        if not text or text in seen:
            continue
        seen.add(text)
        deduped.append(text)
    if not deduped:
        return None
    return separator.join(deduped)


def _wind_summary(rows: list[dict[str, Any]]) -> str | None:
    directions: list[str] = []
    scale_values: set[int] = set()
    for row in rows:
        direction = _clean_text(row.get("windDir"), max_len=40)
        if direction:
            directions.append(direction)
        scale = _to_int(row.get("windScale"))
        if scale is not None:
            scale_values.add(scale)
    direction_text = _unique_join(directions)
    sorted_scales = sorted(scale_values)
    scale_text = None
    if sorted_scales:
        scale_text = (
            f"{sorted_scales[0]}-{sorted_scales[-1]}级"
            if len(sorted_scales) > 1
            else f"{sorted_scales[0]}级"
        )
    if direction_text and scale_text:
        return f"{direction_text}{scale_text}"
    return direction_text or scale_text


def _build_daily_period(
    *,
    period_id: str,
    label: str,
    start_hour: int,
    end_hour: int,
    hourly: list[dict[str, Any]],
    forecast_date: str,
) -> dict[str, Any]:
    hourly_by_hour: dict[int, dict[str, Any]] = {}
    for row in hourly:
        if not isinstance(row, dict):
            continue
        local_time = _shanghai_datetime(row.get("fxTime") or row.get("time"))
        if local_time is None or local_time.date().isoformat() != forecast_date:
            continue
        if not start_hour <= local_time.hour <= end_hour:
            continue
        hourly_by_hour.setdefault(local_time.hour, row)

    rows = [hourly_by_hour[hour] for hour in sorted(hourly_by_hour)]
    expected_hours = end_hour - start_hour + 1
    coverage_hours = len(rows)
    if coverage_hours == 0:
        status = "unknown"
    elif coverage_hours == expected_hours and all(
        row.get("text")
        and row.get("temp") is not None
        and (row.get("pop") is not None or row.get("precip") is not None)
        for row in rows
    ):
        status = "complete"
    else:
        status = "partial"

    temperatures = [
        value for value in (_to_int(row.get("temp")) for row in rows) if value is not None
    ]
    precip_probabilities = [
        value for value in (_to_int(row.get("pop")) for row in rows) if value is not None
    ]
    precip_amounts = [
        value for value in (_to_float(row.get("precip")) for row in rows) if value is not None
    ]
    conditions = [
        _clean_text(row.get("text"), max_len=40)
        for row in rows
        if _clean_text(row.get("text"), max_len=40)
    ]

    return {
        "id": period_id,
        "label": label,
        "start_local": f"{start_hour:02d}:00",
        "end_local": f"{end_hour:02d}:59",
        "status": status,
        "condition": _unique_join(conditions),
        "temp_min_c": min(temperatures) if temperatures else None,
        "temp_max_c": max(temperatures) if temperatures else None,
        "max_precip_probability_pct": max(precip_probabilities) if precip_probabilities else None,
        "max_precip_mm": max(precip_amounts) if precip_amounts else None,
        "wind_summary": _wind_summary(rows),
        "coverage_hours": coverage_hours,
    }


def _daily_periods(hourly: list[dict[str, Any]], forecast_date: str) -> list[dict[str, Any]]:
    return [
        _build_daily_period(
            period_id=period_id,
            label=label,
            start_hour=start_hour,
            end_hour=end_hour,
            hourly=hourly,
            forecast_date=forecast_date,
        )
        for period_id, label, start_hour, end_hour in DAILY_FORECAST_PERIODS
    ]


def _weather_warning_action(warning: dict[str, str]) -> str:
    warning_type = _clean_text(warning.get("type") or warning.get("title"), max_len=80)
    if re.search(r"雷|大风|暴雨|冰雹|强对流", warning_type):
        return "减少空旷处停留，出门带伞，留意官方更新。"
    if re.search(r"高温", warning_type):
        return "户外活动注意补水和防晒。"
    if re.search(r"寒潮|大雪|道路结冰|霜冻", warning_type):
        return "注意保暖和路面湿滑。"
    return "留意官方更新，出行把安全放前面。"


def _weather_warning_summary(
    warnings: list[dict[str, str]], warning_source: dict[str, Any]
) -> dict[str, str]:
    if warnings:
        level_priority = {"red": 0, "orange": 1, "yellow": 2, "blue": 3, "unknown": 4}
        ordered = sorted(
            warnings,
            key=lambda item: level_priority.get(_warning_level_code(item.get("level")), 4),
        )
        if len(ordered) > 1:
            rendered = []
            for item in ordered[:2]:
                sender = _clean_text(item.get("sender"), max_len=80)
                warning_type = _clean_text(
                    item.get("type") or item.get("title") or "天气", max_len=80
                )
                level = _warning_level_copy(item.get("level"))
                rendered.append(f"{sender}{warning_type}{level}预警")
            remaining = len(ordered) - len(rendered)
            if remaining:
                rendered.append(f"另有 {remaining} 条")
            first_action = _weather_warning_action(ordered[0])
            return {
                "status": "present",
                "copy": "；".join([*rendered, first_action]),
                "action": first_action,
            }

        warning = warnings[0]
        warning_type = _clean_text(
            warning.get("type") or warning.get("title") or "天气", max_len=80
        )
        level = _warning_level_copy(warning.get("level"))
        start_time = _clean_text(warning.get("start_time") or "生效时间未标注", max_len=40)
        action = _weather_warning_action(warning)
        return {
            "status": "present",
            "copy": f"{warning_type}{level}预警，{start_time}生效；{action}",
            "action": action,
        }
    if warning_source.get("success"):
        return {
            "status": "none",
            "copy": "截至早上播报时，官方暂无秦托邦天气预警",
            "action": "正常关注天气变化就好。",
        }
    return {
        "status": "unknown",
        "copy": "官方预警数据暂未确认",
        "action": "出门前再看一眼官方天气预警。",
    }


def _weather_morning_reference(current: Any, air_quality: Any) -> dict[str, Any]:
    if not isinstance(current, dict):
        current = {}
    if not isinstance(air_quality, dict):
        air_quality = {}
    parts = []
    text = _clean_text(current.get("text"), max_len=40)
    temp = _clean_text(current.get("temp_c"), max_len=20)
    feels_like = _clean_text(current.get("feels_like_c"), max_len=20)
    humidity = _clean_text(current.get("humidity_pct"), max_len=20)
    precip = _clean_text(current.get("precip_mm"), max_len=20)
    wind_dir = _clean_text(current.get("wind_dir"), max_len=40)
    wind_scale = _clean_text(current.get("wind_scale"), max_len=20)
    wind_speed = _clean_text(current.get("wind_speed_kmh"), max_len=20)
    if text or temp:
        parts.append(f"{text or '天气'}{temp}°C" if temp else text)
    if feels_like:
        parts.append(f"体感{feels_like}°C")
    if humidity:
        parts.append(f"湿度{humidity}%")
    if precip and precip not in {"0", "0.0", "0.00"}:
        parts.append(f"降水{precip}mm")
    if wind_dir or wind_scale:
        wind = f"{wind_dir}{wind_scale}级" if wind_scale else wind_dir
        parts.append(wind)
    elif wind_speed:
        parts.append(f"风速{wind_speed}km/h")
    copy = "今早参考：" + "，".join(parts) if parts else "今早参考：当前温度和风暂未确认"
    return {
        "current": current or None,
        "air_quality": air_quality or None,
        "copy": copy,
    }


def _weather_period_copy(period: dict[str, Any]) -> str:
    label = _clean_text(period.get("label"), max_len=20)
    if period.get("status") == "unknown":
        return f"{label}暂未确认"
    details = []
    condition = _clean_text(period.get("condition"), max_len=80)
    if condition:
        details.append(condition)
    temp_min = period.get("temp_min_c")
    temp_max = period.get("temp_max_c")
    if temp_min is not None and temp_max is not None:
        details.append(f"{temp_min}°C" if temp_min == temp_max else f"{temp_min}-{temp_max}°C")
    max_pop = period.get("max_precip_probability_pct")
    if max_pop is not None:
        details.append(f"降水概率最高{max_pop}%")
    if period.get("status") == "partial":
        details.append("部分时段暂未确认")
    return f"{label}{'，'.join(details)}" if details else f"{label}暂未确认"


def _weather_date_label(forecast_date: str) -> str:
    try:
        parsed = datetime.fromisoformat(forecast_date)
    except ValueError:
        return forecast_date
    return f"{parsed.month}月{parsed.day}日"


def _weather_daily_forecast(
    *,
    hourly: list[dict[str, Any]],
    umbrella_windows: list[dict[str, str]],
    thunderstorm_windows: list[dict[str, str]],
    warnings: list[dict[str, str]],
    warning_source: dict[str, Any],
    current: Any,
    air_quality: Any,
    attributions: list[str],
    forecast_date: str | None = None,
) -> dict[str, Any]:
    forecast_date = forecast_date or _forecast_date()
    periods = _daily_periods(hourly, forecast_date)
    if all(period["coverage_hours"] == 0 for period in periods):
        daily_status = "unknown"
    elif all(period["status"] == "complete" for period in periods):
        daily_status = "complete"
    else:
        daily_status = "partial"

    warning = _weather_warning_summary(warnings, warning_source)
    if daily_status == "unknown":
        rain_copy = "全天分时预报暂不可用"
        thunder_copy = "全天分时预报暂不可用"
    elif daily_status == "partial":
        rain_copy = _weather_window_copy(umbrella_windows, "部分时段降水情况暂未确认")
        thunder_copy = _weather_window_copy(thunderstorm_windows, "部分时段雷暴情况暂未确认")
    else:
        rain_copy = _weather_window_copy(umbrella_windows, "今天白天降水信号不明显")
        thunder_copy = _weather_window_copy(thunderstorm_windows, "今天暂未看到明确雷暴窗口")
    tips = []
    if daily_status != "complete":
        tips.append("分时预报暂未完全确认，出门前再看一眼天气更新。")
    if thunderstorm_windows:
        tips.append("雷阵雨窗口少在树下、空旷处停留。")
    if umbrella_windows:
        tips.append("雨具随身，路面湿滑时慢一点。")
    if warning["status"] == "present":
        tips.append(warning["action"])
    elif warning["status"] == "unknown":
        tips.append("出门前再看一眼官方预警更新。")
    if not tips:
        tips.append("正常出行，傍晚前后再留意一次天气变化。")
    if daily_status == "unknown":
        summary = "今天天气分时预报暂不可用，出门前建议再看更新。"
    elif thunderstorm_windows and daily_status == "partial":
        summary = "今天有雷阵雨风险，但部分时段暂未确认。"
    elif umbrella_windows and daily_status == "partial":
        summary = "今天有降水窗口，但部分时段暂未确认。"
    elif daily_status == "partial":
        summary = "今天天气分时预报不完整，部分时段暂未确认。"
    elif thunderstorm_windows:
        summary = "今天有雷阵雨风险，重点看时段和官方预警。"
    elif umbrella_windows:
        summary = "今天有降水窗口，雨具建议随身。"
    else:
        summary = "今天降水信号不明显，按正常出行准备。"
    morning_reference = _weather_morning_reference(current, air_quality)
    period_copy = "；".join(_weather_period_copy(period) for period in periods)
    lines = [
        f"秦托邦今日天气：{_weather_date_label(forecast_date)}，{summary}",
        f"分时：{period_copy}",
        f"降水/带伞：{rain_copy}",
        f"预警：{warning['copy']}",
        morning_reference["copy"],
    ]
    aqi = ""
    category = ""
    if isinstance(air_quality, dict):
        aqi = _clean_text(air_quality.get("aqi"), max_len=20)
        category = _clean_text(air_quality.get("category"), max_len=40)
    if aqi or category:
        lines.append(f"空气（鄠邑区）：AQI {aqi} {category}".strip())
        if not air_quality.get("pub_time"):
            lines[-1] += "（发布时间未提供）"
    else:
        lines.append("空气（鄠邑区）：AQI 暂未确认")
    if attributions:
        lines.append("来源：" + " ".join(attributions))
    lines.append(f"出行提示：{tips[0]} 二花播报完毕～")
    return {
        "forecast_date": forecast_date,
        "status": daily_status,
        "periods": periods,
        "summary": summary,
        "umbrella": rain_copy,
        "thunderstorm": thunder_copy,
        "warning_status": warning["status"],
        "warning_copy": warning["copy"],
        "outing_tips": tips,
        "morning_reference": morning_reference,
        "broadcast_lines": lines,
        "broadcast_text": "\n".join(lines),
    }


def _qweather_air_quality(data: Any) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    now = data.get("now")
    if isinstance(now, dict):
        return {
            "pub_time": _clean_text(now.get("pubTime"), max_len=40),
            "aqi": _clean_text(now.get("aqi"), max_len=20),
            "category": _clean_text(now.get("category"), max_len=80),
            "primary": _clean_text(now.get("primary"), max_len=80),
        }

    indexes = data.get("indexes")
    if not isinstance(indexes, list) or not indexes:
        return None
    primary_index = next(
        (item for item in indexes if isinstance(item, dict) and item.get("code") == "cn-mee"), None
    )
    if not isinstance(primary_index, dict):
        return None
    pollutant = primary_index.get("primaryPollutant")
    if not isinstance(pollutant, dict):
        pollutant = {}
    health = primary_index.get("health")
    advice = health.get("advice") if isinstance(health, dict) else {}
    if not isinstance(advice, dict):
        advice = {}
    return {
        "pub_time": _clean_text(data.get("pubTime"), max_len=40),
        "aqi": _clean_text(
            primary_index.get("aqiDisplay")
            if primary_index.get("aqiDisplay") is not None
            else primary_index.get("aqi"),
            max_len=20,
        ),
        "category": _clean_text(primary_index.get("category"), max_len=80),
        "primary": _clean_text(pollutant.get("name") or pollutant.get("code"), max_len=80),
        "health_advice": _clean_text(advice.get("generalPopulation"), max_len=200),
        "source_city": DEFAULT_QINTOPIA_WEATHER_QWEATHER_CITY,
    }


DATASETS = ("current", "hourly", "minutely", "weather_alert", "air_quality")
SAFE_REASONS = {
    "adapter_unavailable",
    "dependency_missing",
    "dependency_import_failed",
    "configuration_missing",
    "invalid_host",
    "credential_unavailable",
    "invalid_location",
    "authentication",
    "access_denied",
    "rate_limit",
    "quota",
    "timeout",
    "network_error",
    "invalid_response",
    "http_error",
    "redirect_denied",
    "invalid_range",
    "not_allowed",
    "fallback_unavailable",
}


def _reading(value, low, high):
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if math.isfinite(n) and low <= n <= high else None


def _fields(row):
    if not isinstance(row, dict):
        return {}
    result = {}
    for name, bounds in (
        ("temp", (-100, 100)),
        ("feelsLike", (-150, 150)),
        ("humidity", (0, 100)),
        ("pop", (0, 100)),
        ("precip", (0, 2000)),
        ("windSpeed", (0, 600)),
        ("windScale", (0, 17)),
    ):
        value = _reading(row.get(name), *bounds)
        if value is not None:
            result[name] = format(value, "g")
    for name in ("text", "windDir"):
        value = row.get(name)
        if isinstance(value, str) and re.fullmatch(
            r"[\u4e00-\u9fffA-Za-z0-9 -]{1,32}", value.strip()
        ):
            result[name] = value.strip()
    return result


def _fresh(stamp, now, minutes):
    moment = _shanghai_datetime(stamp)
    return moment is not None and -timedelta(minutes=5) <= now - moment <= timedelta(
        minutes=minutes
    )


def _rows(data, name, now):
    source = data.get(name)
    if not isinstance(source, list):
        return []
    minute = name == "minutely"
    if minute and "updateTime" in data and not _fresh(data["updateTime"], now, 30):
        return []
    floor = now.replace(minute=(now.minute // 5 * 5 if minute else 0), second=0, microsecond=0)
    end = floor + timedelta(hours=2) if minute else (floor + timedelta(days=2)).replace(hour=0)
    by_time = {}
    for row in source:
        if not isinstance(row, dict):
            continue
        stamp = _shanghai_datetime(row.get("fxTime"))
        if (
            not stamp
            or not floor <= stamp < end
            or stamp.second
            or stamp.microsecond
            or stamp.minute % (5 if minute else 60)
        ):
            continue
        values = _fields(row)
        if not values or (minute and "precip" not in values):
            continue
        by_time.setdefault(stamp, {"fxTime": stamp.isoformat(timespec="minutes"), **values})
    return [by_time[k] for k in sorted(by_time)]


def _alerts(data, now):
    metadata = data.get("metadata", {})
    if not isinstance(metadata, dict):
        return None
    zero = metadata.get("zeroResult")
    alerts = data.get("alerts", [] if zero is True else None)
    if not isinstance(alerts, list):
        return None
    if not alerts:
        return [] if zero is True else None
    if zero is not None and zero is not False:
        return None
    active = []
    superseded = set()
    for row in alerts:
        if not isinstance(row, dict):
            continue
        msg = row.get("messageType", {})
        if not isinstance(msg, dict):
            continue
        kind = str(msg.get("code", "alert")).lower()
        if kind in ("cancel", "update") and isinstance(msg.get("supersedes"), list):
            superseded.update(x for x in msg["supersedes"] if isinstance(x, str))
        if kind not in ("alert", "update"):
            continue
        start = row.get("effectiveTime") or row.get("issuedTime")
        end = row.get("expireTime")
        if start and (_shanghai_datetime(start) is None or _shanghai_datetime(start) > now):
            continue
        if end and (_shanghai_datetime(end) is None or _shanghai_datetime(end) <= now):
            continue
        if not (start or end) or (not end and not _fresh(start, now, 24 * 60)):
            continue
        if not isinstance(row.get("eventType"), dict) or not isinstance(
            row["eventType"].get("name"), str
        ):
            continue
        if not re.fullmatch(r"[\u4e00-\u9fffA-Za-z -]{1,32}", row["eventType"]["name"].strip()):
            continue
        active.append(row)
    active = [row for row in active if str(row.get("id")) not in superseded]
    return _qweather_weather_alerts({"alerts": active}) if active else None


def _validate(name, call, now):
    if not isinstance(call, dict):
        return None, "invalid_response"
    if call.get("success") is not True:
        reason = call.get("error")
        return None, reason if isinstance(reason, str) and reason in SAFE_REASONS else "unavailable"
    data = call.get("data")
    if not isinstance(data, dict):
        return None, "invalid_response"
    if name == "weather_alert":
        alerts = _alerts(data, now)
        return alerts, None if alerts is not None else "invalid_response"
    if name == "air_quality":
        aqi = _qweather_air_quality(data)
        if not aqi or _reading(aqi.get("aqi"), 0, 1000) is None:
            return None, "missing_measurement"
        if aqi["pub_time"] and not _fresh(aqi["pub_time"], now, 120):
            return None, "stale"
        aqi.pop("health_advice", None)
        aqi["source_city"] = DEFAULT_QINTOPIA_WEATHER_QWEATHER_CITY
        return aqi, None if aqi["pub_time"] else "publication_time_unknown"
    if name == "current":
        row = data.get("now")
        fields = _fields(row)
        fields.pop("pop", None)
        if not fields:
            return None, "missing_measurement"
        if not _fresh(row.get("obsTime"), now, 60):
            return None, "stale"
        current = _qweather_current(
            {"obsTime": _shanghai_datetime(row["obsTime"]).isoformat(), **fields}
        )
        return current, None if "temp" in fields and "text" in fields else "missing_measurement"
    rows = _rows(data, name, now)
    return (rows, None) if rows else (None, "no_valid_forecast")


def _open_meteo_fallback(needed, days=1):
    lon, lat = DEFAULT_QINTOPIA_WEATHER_LOCATION.split(",")
    params = {"latitude": lat, "longitude": lon, "timezone": "Asia/Shanghai", "forecast_days": days}
    if "current" in needed:
        params["current"] = (
            "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m,precipitation"
        )
    if "hourly" in needed:
        params["hourly"] = (
            "temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m,"
            "weather_code,precipitation_probability,precipitation"
        )
    req = urlrequest.Request(
        "https://api.open-meteo.com/v1/forecast?" + urlencode(params),
        headers={"User-Agent": "qintopia-weather-fallback/2.0"},
    )
    try:
        with urlrequest.urlopen(req, timeout=DEFAULT_OPEN_METEO_TIMEOUT_SECONDS) as response:
            raw = response.read(1_000_001)
            if len(raw) > 1_000_000:
                raise ValueError
            data = json.loads(raw)
        if not isinstance(data, dict):
            raise TypeError
    except (OSError, HTTPException, ValueError, TypeError, RecursionError) as exc:
        reason = "timeout" if isinstance(exc, TimeoutError) else "fallback_unavailable"
        return {name: {"success": False, "error": reason} for name in needed}

    def measurement(entry):
        code = entry.get("weather_code")
        text = None
        if type(code) is int:
            if code in (95, 96, 99):
                text = "雷暴"
            elif code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82):
                text = "有雨"
            elif code in (71, 73, 75, 77, 85, 86):
                text = "有雪"
            elif code in (0, 1, 2, 3):
                text = ("晴", "大部晴朗", "多云", "阴")[code]
        return {
            "text": text,
            "temp": entry.get("temperature_2m"),
            "humidity": entry.get("relative_humidity_2m"),
            "feelsLike": entry.get("apparent_temperature"),
            "windSpeed": entry.get("wind_speed_10m"),
            "pop": entry.get("precipitation_probability"),
            "precip": entry.get("precipitation"),
        }

    current = data.get("current") if isinstance(data.get("current"), dict) else {}
    hourly = data.get("hourly") if isinstance(data.get("hourly"), dict) else {}
    rows = []
    times = hourly.get("time")
    if isinstance(times, list):
        for i, when in enumerate(times[:48]):
            row = {k: v[i] for k, v in hourly.items() if isinstance(v, list) and i < len(v)}
            rows.append({"fxTime": when, **measurement(row)})
    return {
        "current": {
            "success": True,
            "data": {"now": {"obsTime": current.get("time"), **measurement(current)}},
        },
        "hourly": {"success": True, "data": {"hourly": rows}},
    }


def _evidence(name, value):
    if value is None:
        return {}
    if name == "current":
        return {"observed_at": value["obs_time"]}
    if name == "air_quality":
        return {"published_at": value["pub_time"] or None}
    if name == "weather_alert":
        return {"active": len(value)}
    return {"points": len(value), "from": value[0]["fxTime"], "through": value[-1]["fxTime"]}


def _collect(datasets, now, hours, fallback_for):
    bundle = _qweather_call_bundle(DEFAULT_QINTOPIA_WEATHER_LOCATION, datasets, hours)
    values, components = {}, {}
    for name in datasets:
        value, reason = _validate(name, bundle.get(name, {}), now)
        if value and name in ("hourly", "minutely"):
            expected = 24 if name == "minutely" else hours
            if len(value) < expected or (
                name == "hourly"
                and any(not row.get("temp") or not row.get("text") for row in value)
            ):
                reason = "partial_coverage"
        values[name] = value
        components[name] = {
            "source": "qweather",
            "status": "unavailable" if value is None else "partial" if reason else "healthy",
            "reason": reason,
            **_evidence(name, value),
        }
    needed = {key for key in fallback_for if key in datasets and values[key] is None}
    if needed:
        fallback = _open_meteo_fallback(needed, 2 if hours + now.hour > 24 else 1)
        for name in needed:
            value, reason = _validate(name, fallback.get(name, {}), now)
            if value is not None:
                values[name] = value
                components[name].update(
                    source="open_meteo_fallback", status="degraded", **_evidence(name, value)
                )
            else:
                components[name]["fallback_reason"] = reason
    return values, components


def _primary_status(components):
    states = {entry["status"] for entry in components.values()}
    if states == {"healthy"}:
        return "healthy"
    if not states.intersection({"healthy", "partial"}):
        return "unavailable"
    return "partial"


def probe_primary():
    """No fallback, no original response, no channel and no authorization change."""
    if not _location_valid():
        return {"primary_status": "unavailable", "error": "location_mismatch"}
    now = _shanghai_datetime(_qintopia_weather_now_iso())
    _, components = _collect(DATASETS, now, 24, ())
    return {
        "request_id": uuid.uuid4().hex,
        "primary_status": _primary_status(components),
        "generated_at": now.isoformat(),
        "components": components,
    }


def _windows(hourly, minutely):
    minute = _annotate_windows(
        _time_windows(minutely, _qweather_precip_minute, "fxTime", max_windows=8, step_minutes=5),
        minutely,
        _qweather_precip_minute,
        "分钟级降水预报",
    )
    rain = _annotate_windows(
        _time_windows(hourly, _qweather_rainy_hour, "fxTime", max_windows=8),
        hourly,
        _qweather_rainy_hour,
        "小时预报有降水信号",
    )
    thunder = _annotate_windows(
        _time_windows(hourly, _qweather_thunder_hour, "fxTime"),
        hourly,
        _qweather_thunder_hour,
        "小时预报有雷暴信号",
    )
    return sorted([*minute, *rain], key=lambda item: item["start"])[:8], thunder


def _attribute(components):
    """Use the providers' reviewed notices, never arbitrary upstream links or text."""
    collected = []
    for name, item in components.items():
        if item["status"] == "unavailable":
            continue
        notices = []
        if item["source"] in {"qweather", "mixed"}:
            notices.append("https://developer.qweather.com/attribution.html")
            if name in {"weather_alert", "warnings"}:
                notices.append("当前预警数据可能存在延迟或信息过时，以官方数据发布为准。")
        if item["source"] in {"open_meteo_fallback", "mixed"}:
            notices.append("Open-Meteo https://open-meteo.com/")
        item["attributions"] = notices
        collected.extend(notices)
    return list(dict.fromkeys(collected))


def _day(values, now, attributions):
    day = now.date().isoformat()
    hours = [r for r in values.get("hourly") or [] if r["fxTime"].startswith(day)]
    minutes = [r for r in values.get("minutely") or [] if r["fxTime"].startswith(day)]
    # Keep the established compact broadcast windows separate from rolling evidence.
    near = next(
        (_shanghai_datetime(r["fxTime"]) for r in minutes if _qweather_precip_minute(r)), None
    )
    later = [
        r
        for r in hours
        if near is None or _shanghai_datetime(r["fxTime"]) > near + timedelta(hours=2)
    ]
    rain, thunder = _windows(later, minutes)
    if near is not None:
        _, thunder = _windows(hours, [])
    alerts = values.get("weather_alert")
    daily = _weather_daily_forecast(
        hourly=hours,
        umbrella_windows=rain,
        thunderstorm_windows=thunder,
        warnings=alerts or [],
        warning_source={"success": alerts is not None},
        current=values.get("current"),
        air_quality=values.get("air_quality"),
        attributions=attributions,
        forecast_date=day,
    )
    return daily, rain, thunder


def _summary(components, usable):
    statuses = {c["status"] for c in components.values()}
    if not usable:
        return "unavailable"
    if "degraded" in statuses:
        return "degraded"
    return "healthy" if statuses == {"healthy"} else "partial"


def _payload(values, components, now, usable):
    daily, rain, thunder = _day(values, now, _attribute(components))
    status = _summary(components, usable)
    degraded = status == "degraded"
    errors = {
        name: {"error": item["reason"]} for name, item in components.items() if item["reason"]
    }
    limitations = []
    if values.get("weather_alert") is None:
        limitations.append("官方预警未确认，不可推断没有预警")
    if not values.get("minutely"):
        limitations.append("no minute-level precipitation conclusion")
    if not values.get("air_quality"):
        limitations.append("空气质量未确认")
    elif not values["air_quality"].get("pub_time"):
        limitations.append("空气质量发布时间未提供")
    if degraded:
        limitations.append("备用趋势仅限标注的实况或小时数据")
    result = {
        "success": usable,
        "skill": QINTOPIA_WEATHER_TOOL,
        "request_id": uuid.uuid4().hex,
        "source": "weather_unavailable"
        if not usable
        else "open_meteo_fallback"
        if degraded
        else "qweather_mcp",
        "provider": "Open-Meteo" if degraded else "QWeather",
        "primary_status": _primary_status(components),
        "transport": "https",
        "status": status,
        "components": components,
        "generated_at": now.isoformat(timespec="seconds"),
        "location": {
            "name": DEFAULT_QINTOPIA_WEATHER_LOCATION_NAME,
            "coordinates": DEFAULT_QINTOPIA_WEATHER_LOCATION,
            "fixed": True,
        },
        "current": values.get("current"),
        "air_quality": values.get("air_quality"),
        "warnings": values.get("weather_alert") or [],
        "warning_status": daily["warning_status"],
        "warning_source": "weatheralert_v1" if values.get("weather_alert") is not None else None,
        "daily_forecast": daily,
        "morning_reference": daily["morning_reference"],
        "morning_broadcast": daily["broadcast_text"] if usable else "",
        "umbrella_windows": rain,
        "thunderstorm_windows": thunder,
        "limitations": limitations,
        "guardrails": {
            "fixed_location_only": True,
            "allowed_mcp_tools": sorted(QWEATHER_ALLOWED_MCP_TOOLS),
            "excluded_capabilities": [
                "tropical_cyclone_typhoon",
                "ocean_marine",
                "solar_radiation",
            ],
        },
    }
    if errors:
        result["partial_errors"] = errors
        if degraded or not usable:
            result["qweather_errors"] = errors
    if not usable:
        result["error"] = "weather_unavailable"
    return result


def _forecast_points(window, name, rows, source):
    points = {}
    for row in rows or ():
        stamp = row["fxTime"]
        if stamp not in window.points[name]:
            continue
        weather = _qweather_current(row)
        weather["precip_probability_pct"] = row.get("pop")
        fields = window.select(name, weather)
        if fields:
            points[stamp] = {"valid_at": stamp, "source": source, **fields}
    return points


def _scope(window, name, value, component, source="qweather"):
    """Reassess availability for this request, not the supplier's larger horizon."""
    if name == "current":
        fields = window.select(name, value)
        if fields:
            value = {"obs_time": value["obs_time"], **fields}
            missing = window.missing(name, fields)
            component["missing_metrics"] = missing
            if window.metrics:
                component.update(
                    status="partial" if missing else "healthy",
                    reason="missing_measurement" if missing else None,
                )
            return value
        if value:
            component.pop("observed_at", None)
            component.update(status="unavailable", reason="missing_measurement")
        return None
    if name not in query.STEP:
        return value
    points = _forecast_points(window, name, value, source)
    for key in ("points", "from", "through"):
        component.pop(key, None)
    if not points:
        reason = "outside_requested_window" if value else component["reason"]
        component.update(status="unavailable", reason=reason)
        return {}
    complete = window.coverage(name, points)["status"] == "complete"
    component.update(
        status="healthy" if complete else "partial", reason=None if complete else "partial_coverage"
    )
    return points


def _supplement(window, now, values, components):
    needed = set()
    if "current" in values and values["current"] is None:
        needed.add("current")
    if "hourly" in values:
        coverage = window.coverage("hourly", values["hourly"])
        if coverage["missing_at"] or coverage["missing_metrics"]:
            needed.add("hourly")
    if not needed:
        return
    fallback = _open_meteo_fallback(needed, window.days)
    for name in needed:
        item = components[name]
        value, reason = _validate(name, fallback.get(name, {}), now)
        if value is None:
            item["fallback_reason"] = reason
            continue
        if name == "current":
            secondary = {}
            selected = _scope(window, name, value, secondary, "open_meteo_fallback")
            if not selected:
                item["fallback_reason"] = "missing_measurement"
                continue
            values[name] = selected
            item.update(
                observed_at=selected["obs_time"],
                missing_metrics=secondary["missing_metrics"],
                source="open_meteo_fallback",
                status="degraded",
            )
            continue
        primary = values["hourly"]
        existed = bool(primary)
        added = False
        for stamp, row in _forecast_points(window, name, value, "open_meteo_fallback").items():
            if stamp not in primary:
                primary[stamp] = row
                added = True
            else:
                # Do not replace an official measurement, even when it is zero.
                missing = window.missing(name, primary[stamp])
                extra = {
                    field: row[field]
                    for metric in missing
                    for field in query.METRICS[metric]
                    if field in row
                }
                if extra:
                    primary[stamp].update(extra, source="mixed", fallback_fields=sorted(extra))
                    added = True
        if added:
            item.update(source="mixed" if existed else "open_meteo_fallback", status="degraded")
        else:
            item["fallback_reason"] = "no_additional_evidence"


def _consult(datasets, window, now):
    # Ignore unsupported time slices before charging a provider request.
    names = ["weather_alert" if d == "warnings" else d for d in datasets]
    requested = [n for n in names if n not in query.STEP or window.points[n]]
    values, components = _collect(requested, now, window.hours, ()) if requested else ({}, {})
    for name in names:
        item = components.setdefault(
            name, {"status": "unavailable", "reason": "outside_forecast_range", "source": None}
        )
        values[name] = _scope(window, name, values.get(name), item)
    primary_status = _primary_status(components)
    _supplement(window, now, values, components)
    _attribute(components)
    result = {}
    coverage = {}
    for name in names:
        value = values[name]
        if name in query.STEP:
            coverage[name] = window.coverage(name, value)
            result[name] = [value[t] for t in sorted(value)]
            if value:
                components[name].update(
                    points=len(value), **{"from": min(value), "through": max(value)}
                )
        elif name == "weather_alert":
            result["warnings"] = value or []
            result["warning_status"] = (
                "unknown" if value is None else "present" if value else "none"
            )
            components["warnings"] = components.pop("weather_alert")
        else:
            result[name] = value
    if window.forecast:
        result.update(window=window.describe(), coverage=coverage)
    usable = any(item["status"] != "unavailable" for item in components.values())
    status = _summary(components, usable)
    limitations = []
    if window.past_excluded:
        limitations.append("已排除过去时段")
    if any(part["status"] != "complete" for part in coverage.values()):
        limitations.append("只报告有数据的时段和指标，不能将缺测视为零或据此判断全天")
    if status == "degraded":
        limitations.append("Open-Meteo 仅补充标明的实况或小时趋势")
    if result.get("warning_status") == "unknown":
        limitations.append("官方预警未确认")
    if "air_quality" in result and not (result["air_quality"] or {}).get("pub_time"):
        limitations.append("区域 AQI 发布时间或读数未确认")
    result.update(
        success=usable,
        status=status,
        primary_status=primary_status,
        components=components,
        limitations=limitations,
        request_id=uuid.uuid4().hex,
        skill=QINTOPIA_WEATHER_TOOL,
        location={
            "name": DEFAULT_QINTOPIA_WEATHER_LOCATION_NAME,
            "coordinates": DEFAULT_QINTOPIA_WEATHER_LOCATION,
            "fixed": True,
        },
        generated_at=now.isoformat(timespec="seconds"),
    )
    if not usable:
        result["error"] = "weather_unavailable"
    return _json(result)


def _reject(reason):
    return _json(
        {
            "success": False,
            "status": "unavailable",
            "skill": QINTOPIA_WEATHER_TOOL,
            "error": reason,
            "warning_status": "unknown",
            "guardrails": {"fixed_location_only": True},
        }
    )


def handle_qintopia_weather_lookup(args: dict[str, Any], **_: Any) -> str:
    if not _location_valid():
        return _reject("location_mismatch: expected approved fixed lon,lat coordinates and region")
    properties = QINTOPIA_WEATHER_LOOKUP_SCHEMA["parameters"]["properties"]
    if (
        not isinstance(args, dict)
        or set(args) - set(properties)
        or not isinstance(args.get("query", ""), str)
        or len(args.get("query", "")) > 1200
    ):
        return _reject("invalid_arguments")
    now = _shanghai_datetime(_qintopia_weather_now_iso())
    intent = args.get("intent", "general")
    if not isinstance(intent, str) or intent not in properties["intent"]["enum"]:
        return _reject("invalid_arguments")
    explicit = bool({"datasets", "metrics", "start_time", "end_time"}.intersection(args))
    try:
        datasets = query.selection(
            args.get("datasets", ["hourly"] if explicit else ["hourly", "minutely"]), query.DATASETS
        )
        window = query.Window(args, now, datasets)
    except ValueError as exc:
        return _reject(str(exc))
    if explicit:
        return _consult(datasets, window, now)

    # Keep the original full morning payload for existing callers. Its date
    # filter must never trim the rolling evidence for a cross-midnight question.
    required = {
        "current": ("current",),
        "warning": ("weather_alert",),
        "air_quality": ("air_quality",),
        "umbrella": ("hourly", "minutely"),
        "thunderstorm": ("hourly",),
        "general": ("current", "hourly", "minutely"),
    }
    needs = required[intent]
    hours = max(window.hours, 24)
    values, components = _collect(DATASETS, now, hours, set(needs) & {"current", "hourly"})
    visible = {
        key: [r for r in values.get(key) or [] if r["fxTime"] in window.points[key]]
        for key in ("hourly", "minutely")
        if key in window.points
    }
    usable = any(
        bool(visible[name]) if name in visible else values[name] is not None for name in needs
    )
    result = _payload(values, components, now, usable)
    if "hours" in args:
        result["window"] = window.describe()
        result["coverage"] = {
            key: window.coverage(
                key, _forecast_points(window, key, rows, components[key]["source"])
            )
            for key, rows in visible.items()
        }
        rain, thunder = _windows(visible["hourly"], visible.get("minutely", []))
        result["rolling"] = {"umbrella_windows": rain, "thunderstorm_windows": thunder}
        if args["hours"] < 24:
            result.update(result["rolling"])
    return _json(result)


def check_weather_lookup_requirements() -> bool:
    return _location_valid()
