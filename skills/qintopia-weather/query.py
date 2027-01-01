"""Selection and time coverage for a fixed-location query. No text routing or I/O."""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta

DATASETS = ("current", "hourly", "minutely", "warnings", "air_quality")
METRICS = {
    "temperature": ("temp_c",),
    "feels_like": ("feels_like_c",),
    "humidity": ("humidity_pct",),
    "condition": ("text",),
    "wind": ("wind_dir", "wind_scale", "wind_speed_kmh"),
    "precipitation": ("precip_mm",),
    "precipitation_probability": ("precip_probability_pct",),
}
SUPPORTED = {
    "current": set(METRICS) - {"precipitation_probability"},
    "hourly": set(METRICS),
    "minutely": {"precipitation"},
}
STEP = {"hourly": timedelta(hours=1), "minutely": timedelta(minutes=5)}


def selection(value, choices):
    if (
        not isinstance(value, list)
        or not 1 <= len(value) <= len(choices)
        or not all(isinstance(x, str) and x in choices for x in value)
        or len(value) != len(set(value))
    ):
        raise ValueError("invalid_selection")
    return tuple(value)


def timestamp(value, zone):
    if isinstance(value, str) and re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?:Z|[+-](?:0\d|1[0-4]):[0-5]\d)",
        value,
    ):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(zone)
        except (ValueError, OverflowError):
            pass
    raise ValueError("invalid_time")


def iso(dt):
    return dt.isoformat(timespec="seconds" if dt.second else "minutes")


class Window:
    """Point forecasts are half-open. Never count an earlier sample as future rain."""

    def __init__(self, args, now, datasets):
        self.metrics = selection(args["metrics"], METRICS) if "metrics" in args else ()
        if self.metrics:
            applicable = [SUPPORTED[k] for k in datasets if k in SUPPORTED]
            if not set(self.metrics) <= set().union(*applicable) or any(
                not support.intersection(self.metrics) for support in applicable
            ):
                raise ValueError("incompatible_metrics")
        self.forecast = bool(set(STEP).intersection(datasets))
        if not self.forecast and {"hours", "start_time", "end_time"}.intersection(args):
            raise ValueError("forecast_dataset_required")
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if "start_time" in args or "end_time" in args:
            if "hours" in args:
                raise ValueError("ambiguous_range")
            start = timestamp(args.get("start_time"), now.tzinfo)
            end = timestamp(args.get("end_time"), now.tzinfo)
            if start < day or end > day + timedelta(days=2) or end <= max(start, now):
                raise ValueError("invalid_range")
        else:
            hours = args.get("hours", 24 if "hourly" in datasets else 2)
            if type(hours) is not int or not 1 <= hours <= 24:
                raise ValueError("invalid_range")
            start, end = now, now + timedelta(hours=hours)
        self.start, self.end = max(start, now), end
        self.past_excluded = start < now
        self.days = 1 if end <= day + timedelta(days=1) else 2
        # QWeather may begin with this hour or the next one. Request enough
        # points to reach the exclusive upper bound, then trim by actual time.
        self.hours = math.ceil(
            (end - now.replace(minute=0, second=0, microsecond=0)) / STEP["hourly"]
        )
        self.points = {}
        self.minute_limit = now.replace(
            minute=now.minute // 5 * 5, second=0, microsecond=0
        ) + timedelta(hours=2)
        for dataset, step in STEP.items():
            if dataset not in datasets:
                continue
            first = math.ceil((self.start - day) / step)
            last = math.ceil(
                ((min(end, self.minute_limit) if dataset == "minutely" else end) - day) / step
            )
            self.points[dataset] = [iso(day + i * step) for i in range(first, last)]

    def describe(self):
        return {
            "start": iso(self.start),
            "end": iso(self.end),
            "end_exclusive": True,
            "past_excluded": self.past_excluded,
            "timezone": "Asia/Shanghai",
        }

    def fields(self, dataset):
        return [name for name in (self.metrics or METRICS) if name in SUPPORTED[dataset]]

    def select(self, dataset, row):
        if not row:
            return {}
        return {
            key: row[key]
            for name in self.fields(dataset)
            for key in METRICS[name]
            if row.get(key) not in (None, "")
        }

    def missing(self, dataset, row):
        # Unfiltered requests still need baseline observations. They do not
        # require every optional field the provider might happen to offer.
        baseline = ("precipitation",) if dataset == "minutely" else ("temperature", "condition")
        required = self.fields(dataset) if self.metrics else baseline
        return [metric for metric in required if not any(field in row for field in METRICS[metric])]

    def coverage(self, dataset, rows):
        """Count only actually available time points, recording internal gaps."""
        expected = self.points[dataset]
        missing_at = [point for point in expected if point not in rows]
        missing_metrics = {}
        for point in expected:
            if point in rows:
                for metric in self.missing(dataset, rows[point]):
                    missing_metrics.setdefault(metric, []).append(point)
        limited = dataset == "minutely" and self.end > self.minute_limit
        partial = limited or missing_at or missing_metrics or self.past_excluded
        summary = {
            "status": "unknown" if not rows else "partial" if partial else "complete",
            "resolution_minutes": int(STEP[dataset].total_seconds() / 60),
            "expected_points": len(expected),
            "available_points": len(rows),
            "missing_at": missing_at,
            "missing_metrics": missing_metrics,
        }
        if limited:
            summary["supported_until"] = iso(self.minute_limit)
        return summary
