"""Read one Beijing day from PostgreSQL and build the same evidence for both profiles."""

import base64
import bisect
import re
from collections import defaultdict
from datetime import datetime

import sensors
from history_store import (
    CODES,
    MINUTE,
    area_windows,
    climate_devices,
    connect,
    day_bounds,
)

GAP = 30 * MINUTE


def spans(start, end, coverage, floor, assigned=None):
    bounds = {start, end}
    if start < floor < end:
        bounds.add(floor)
    for a, b, _ in coverage:
        bounds.update((max(start, a), min(end, b)))
    for a, b in assigned or ():
        bounds.update((a, b))
    result = []
    edges = sorted(bounds)
    for a, b in zip(edges, edges[1:]):
        sources = {s for x, y, s in coverage if x <= a and b <= y}
        status = (
            "unassigned"
            if assigned is not None and not any(x <= a < y for x, y in assigned)
            else "complete"
            if sources - {"expired"}
            else "expired"
            if "expired" in sources or b <= floor
            else "pending"
        )
        if result and result[-1][2] == status:
            result[-1] = (result[-1][0], b, status)
        else:
            result.append((a, b, status))
    return result


def stamp(ms):
    return datetime.fromtimestamp(ms / 1000, sensors.BEIJING).isoformat(
        timespec="milliseconds"
    )


def gap_ranges(points, coverage, start, end):
    """A time gap is absence of reports; completed coverage determines its meaning."""
    times = [r[0] for r in points]
    result = []
    for a, b, state in coverage:
        if state != "complete":
            result.append((a, b, state))
            continue
        inside = times[bisect.bisect_left(times, a) : bisect.bisect_right(times, b)]
        for x, y in zip([a, *inside], [*inside, b]):
            if y - x > GAP or (not times and a == start and b == end):
                result.append((x, y, "no_report"))
    return result


def point(ms, value):
    return {"time": stamp(ms), "value": value}


def display_value(code, value, unit):
    if value is None:
        return None
    if (
        code == "humidity_value"
        and unit == "%"
        or code == "temp_current"
        and unit in ("℃", "°C", "C")
    ):
        return float(value)
    if code == "temp_current" and unit in ("℉", "°F", "F"):
        return round((float(value) - 32) * 5 / 9, 4)
    return None


def metric(rows, coverage, start, end, minute):
    runs, active = [], []
    gaps = gap_ranges(rows, coverage, start, end)
    complete = [(a, b) for a, b, state in coverage if state == "complete"]
    for ms, val in rows:
        if val is None:
            active = []
            continue
        if (
            not active
            or ms - active[-1][0] > GAP
            or not any(a <= active[-1][0] <= ms < b for a, b in complete)
        ):
            active = []
            runs.append(active)
        active.append((ms, val))
    points = [p for run in runs for p in run]
    values = [p[1] for p in points]
    result = {
        "count": len(rows),
        "unit_unconfirmed": len(rows) - len(points),
        "range": [min(values), max(values)] if values else None,
        "first_report": stamp(rows[0][0]) if rows else None,
        "last_report": stamp(rows[-1][0]) if rows else None,
        "gaps": [{"from": stamp(a), "to": stamp(b), "status": s} for a, b, s in gaps],
    }
    if minute is not None:
        matches = [(ms, v) for ms, v in rows if minute <= ms < minute + MINUTE]
        result["at_minute"] = {
            "reports": len(matches),
            "first": point(*matches[0]) if matches else None,
            "last": point(*matches[-1]) if matches else None,
            "coverage": next(s for a, b, s in coverage if a <= minute < b),
        }
    return result, runs, gaps


def largest_rise(runs):
    """Largest measured increase within one hour, inside a continuous segment."""
    from collections import deque

    best = None
    for run in runs:
        lows = deque()
        for ms, value in run:
            while lows and ms - lows[0][0] > 60 * MINUTE:
                lows.popleft()
            if lows and value > lows[0][1]:
                increase = value - lows[0][1]
                if best is None or increase > best[0]:
                    best = (increase, lows[0], (ms, value))
            while lows and lows[-1][1] >= value:
                lows.pop()
            lows.append((ms, value))
    if best:
        return {
            "from": point(*best[1]),
            "to": point(*best[2]),
            "delta_C": round(best[0], 3),
        }
    return None


def read_history(areas, date, devices, profiles, at=None, database=None):
    if (
        not isinstance(areas, list)
        or not 1 <= len(areas) <= 4
        or not all(isinstance(a, str) and 0 < len(a.strip()) <= 128 for a in areas)
    ):
        raise sensors.QueryError("请选择一至四个已登记区域。")
    try:
        day, start, end = day_bounds(date)
    except (ValueError, TypeError, OverflowError):
        raise sensors.QueryError("请填写 YYYY-MM-DD 北京日期或「昨天」。") from None
    if at is not None and (
        not isinstance(at, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", at)
    ):
        raise sensors.QueryError("时刻请填北京时间 HH:mm。")
    minute = None if at is None else start + (int(at[:2]) * 60 + int(at[3:])) * MINUTE
    climate = climate_devices(devices, profiles)
    by_id = {d["device_id"]: d for d, _ in climate}
    registered = {d["area"] for d, _ in climate}
    registered.update(h["area"] for d, _ in climate for h in d.get("history_areas", []))
    series = []
    with (database or (lambda: connect(readonly=True)))() as db, db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        historical = db.execute("SELECT DISTINCT area FROM coverage").fetchall()
        names = sorted(registered | {r[0] for r in historical})
        keys = list(dict.fromkeys(sensors.lookup_key(a.strip()) for a in areas))
        for key in keys:
            labels = [name for name in names if sensors.lookup_key(name) == key]
            if not labels:
                raise sensors.QueryError("历史登记中找不到该区域，请先核对区域名称。")
            assigned = {}
            expected = set()
            for device, _ in climate:
                did = device["device_id"]
                timeline = device.get("history_areas")
                if timeline:
                    since = max(start, timeline[0]["from_ms"])
                    active = area_windows(device, since, end) if since < end else []
                    assigned[did] = [(a, b) for area, a, b in active if area in labels]
                    if assigned[did]:
                        expected.add(did)
                elif device["area"] in labels:
                    expected.add(did)
            records = db.execute(
                """SELECT device_id,code,reported_ms,value,unit FROM observations
                WHERE area=ANY(%s) AND reported_ms>=%s AND reported_ms<%s ORDER BY reported_ms""",
                (labels, start, end),
            ).fetchall()
            data = defaultdict(list)
            for did, code, ms, value, unit in records:
                if did not in assigned or any(a <= ms < b for a, b in assigned[did]):
                    data[did, code].append((ms, display_value(code, value, unit)))
            windows = defaultdict(list)
            for did, a, b, source in db.execute(
                """SELECT device_id,start_ms,end_ms,source FROM coverage
                    WHERE area=ANY(%s) AND start_ms<%s AND end_ms>%s""",
                (labels, end, start),
            ):
                for x, y in assigned.get(did, [(start, end)]):
                    lo, hi = max(a, x), min(b, y)
                    if lo < hi:
                        windows[did].append((lo, hi, source))
            for n, did in enumerate(
                sorted(expected | set(windows) | {k[0] for k in data}), 1
            ):
                progress = db.execute(
                    "SELECT next_ms,cloud_floor_ms FROM progress WHERE device_id=%s",
                    (did,),
                ).fetchone()
                segments = spans(
                    start,
                    end,
                    windows[did],
                    progress[1] if progress else 0,
                    assigned.get(did),
                )
                summary = {
                    "area": labels[0],
                    "display_area": sensors.display_area(labels[0]),
                    "device": by_id.get(did, {}).get("name", f"历史设备 {n}"),
                    "sync_through": stamp(progress[0]) if progress else None,
                    "coverage": [
                        {"from": stamp(a), "to": stamp(b), "status": s}
                        for a, b, s in segments
                    ],
                    "metrics": {},
                }
                failure = db.execute(
                    """SELECT start_ms,end_ms,error_code FROM sync_failures
                    WHERE device_id=%s AND area=ANY(%s) AND start_ms<%s AND end_ms>%s""",
                    (did, labels, end, start),
                ).fetchone()
                if failure:
                    summary["failed_window"] = {
                        "from": stamp(failure[0]),
                        "to": stamp(failure[1]),
                        "error": failure[2],
                    }
                plots = {}
                for code, unit in zip(CODES, ("℃", "%")):
                    stats, runs, gaps = metric(
                        data[did, code], segments, start, end, minute
                    )
                    stats["unit"] = unit
                    if code == "temp_current":
                        stats["largest_rise_within_one_hour"] = largest_rise(runs)
                    summary["metrics"][code] = stats
                    plots[code] = (runs, gaps)
                series.append((summary, plots))
            if not expected and not windows and not data:
                series.append(
                    (
                        {
                            "area": labels[0],
                            "display_area": sensors.display_area(labels[0]),
                            "device": "该日无已登记设备",
                            "coverage": [],
                            "metrics": {},
                        },
                        {},
                    )
                )
    if len(series) > 16:
        raise sensors.QueryError("所选区域设备过多，请分区域查询。")
    from history_chart import render

    chart = render(day, start, end, series)
    return {
        "ok": True,
        "date": day,
        "timezone": "Asia/Shanghai",
        "at": at,
        "devices": [s for s, _ in series],
        "chart_jpeg": base64.b64encode(chart).decode("ascii"),
    }
