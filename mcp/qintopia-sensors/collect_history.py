#!/usr/bin/env python3
"""One no-model polling cycle for every registered climate sensor."""

import argparse
import json
import re
import sys
import time
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote, urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sensors
from history_store import (
    CODES,
    DAY,
    MINUTE,
    area_windows,
    climate_devices,
    connect,
    cover,
    lock_device,
    write_rows,
)
from service import Reader


def error_code(exc):
    match = re.match(r"涂鸦(?:错误码 | HTTP )([0-9]+)", str(exc))
    if match:
        return "tuya_" + match[1]
    if isinstance(exc, ValueError) and re.fullmatch(r"[a-z_]{1,48}", str(exc)):
        return str(exc)
    return type(exc).__name__


def report_pages(get, device_id, codes, start, end):
    cursor = ""
    seen = set()
    while True:
        params = {
            "codes": ",".join(sorted(codes)),
            "start_time": start,
            "end_time": end - 1,
            "size": 100,
            "last_row_key": cursor,
        }
        query = urlencode(sorted(params.items()), quote_via=quote, safe=",")
        page = get(f"/v2.1/cloud/thing/{device_id}/report-logs?{query}")["result"]
        if not isinstance(page, dict):
            raise ValueError("invalid_page")
        if page.get("deviceId", page.get("device_id", device_id)) != device_id:
            raise ValueError("unexpected_device")
        more = page.get("hasMore", page.get("has_more"))
        # Tuya can omit the array on an empty initial query, returning only this flag.
        if not cursor and more is False and len(page) == 1:
            return
        if type(more) is not bool or not isinstance(page.get("logs"), list):
            raise ValueError("invalid_page")
        for row in page["logs"]:
            ms = row.get("eventTime", row.get("event_time"))
            code = row["code"]
            if type(ms) is not int or not start <= ms < end or code not in codes:
                raise ValueError("invalid_report")
            yield ms, code, row["value"]
        if not more:
            return
        cursor = page.get("lastRowKey", page.get("last_row_key"))
        if (
            not isinstance(cursor, str)
            or not cursor.strip()
            or cursor in seen
            or len(cursor) > 4096
        ):
            raise ValueError("invalid_cursor")
        seen.add(cursor)


def numeric(raw):
    if type(raw) not in (int, str) or not re.fullmatch(r"-?[0-9]{1,18}", str(raw)):
        raise ValueError("invalid_raw_integer")
    return int(raw)


def scaled(raw, definition):
    scale = definition.get("scale", 0)
    if type(scale) is not int or not 0 <= scale <= 10:
        raise ValueError("invalid_model_scale")
    return Decimal(raw).scaleb(-scale)


def collect_window(db, get, device, model, start, end, area):
    did = device["device_id"]
    metrics = {c: model[c] for c in CODES if c in model}
    selectors = {v["unit_from"]["code"] for v in metrics.values() if "unit_from" in v}
    events = sorted(
        report_pages(get, did, set(metrics) | selectors, start, end),
        key=lambda r: (r[0], r[1] not in selectors),
    )
    state = dict(
        db.execute(
            """SELECT DISTINCT ON (code) code,setting FROM unit_reports
        WHERE device_id=%s AND reported_ms<%s ORDER BY code,reported_ms DESC""",
            (did, start),
        ).fetchall()
    )
    rows = []
    for ms, code, raw in events:
        if code in selectors:
            if not isinstance(raw, str) or not 0 < len(raw) <= 64:
                raise ValueError("invalid_unit_report")
            result = db.execute(
                """INSERT INTO unit_reports VALUES (%s,%s,%s,%s)
                ON CONFLICT (device_id,code,reported_ms) DO UPDATE SET setting=EXCLUDED.setting
                WHERE unit_reports.setting=EXCLUDED.setting""",
                (did, code, ms, raw),
            )
            if result.rowcount != 1:
                raise ValueError("conflicting_unit_reports")
            state[code] = raw
            continue
        definition = metrics[code]
        unit = definition.get("unit")
        selector = definition.get("unit_from")
        if selector:
            unit = selector["values"].get(state.get(selector["code"]))
        value = numeric(raw)
        rows.append(
            (
                did,
                code,
                ms,
                area,
                value,
                scaled(value, definition) if unit else None,
                unit,
            )
        )
    write_rows(db, rows, "cloud")
    return len(rows)


def sync_device(db, get, device, model, now, retention, overlap, window, log):
    did = device["device_id"]
    if not lock_device(db, did):
        log(dict(area=device["area"], status="busy"))
        return
    saved = db.execute(
        "SELECT next_ms,area FROM progress WHERE device_id=%s", (did,)
    ).fetchone()
    floor = now - retention
    if saved and saved[1] != device["area"] and not device.get("history_areas"):
        raise ValueError("historical_area_binding_required")
    if saved and saved[0] > now:
        raise ValueError("clock_before_progress")
    pos = min(saved[0], max(floor, saved[0] - overlap)) if saved else floor
    failed = db.execute(
        "SELECT start_ms FROM sync_failures WHERE device_id=%s", (did,)
    ).fetchone()
    if failed:
        pos = min(pos, failed[0])
    while pos < now:
        expired = pos < floor
        limit = floor if expired else min(now, pos + window)
        for area, start, end in area_windows(device, pos, limit):
            try:
                with db.transaction():
                    count = (
                        0
                        if expired
                        else collect_window(db, get, device, model, start, end, area)
                    )
                    cover(db, did, area, start, end, "expired" if expired else "cloud")
                    db.execute(
                        "DELETE FROM sync_failures WHERE device_id=%s AND end_ms<=%s",
                        (did, end),
                    )
                    db.execute(
                        """INSERT INTO progress(device_id,next_ms,area,cloud_floor_ms) VALUES (%s,%s,%s,%s)
                        ON CONFLICT (device_id) DO UPDATE SET next_ms=EXCLUDED.next_ms,
                        area=EXCLUDED.area,cloud_floor_ms=EXCLUDED.cloud_floor_ms,updated_at=now()
                        WHERE progress.next_ms<=EXCLUDED.next_ms""",
                        (did, end, device["area"], floor),
                    )
                log(
                    dict(
                        area=area,
                        start_ms=start,
                        end_ms=end,
                        reports=count,
                        status="expired" if expired else "complete",
                    )
                )
            except Exception as exc:
                db.execute(
                    """INSERT INTO sync_failures(device_id,area,start_ms,end_ms,error_code)
                    VALUES (%s,%s,%s,%s,%s) ON CONFLICT (device_id) DO UPDATE SET
                    area=EXCLUDED.area,start_ms=EXCLUDED.start_ms,end_ms=EXCLUDED.end_ms,
                    error_code=EXCLUDED.error_code,observed_at=now()""",
                    (did, area, start, end, error_code(exc)),
                )
                log(
                    dict(
                        area=area,
                        start_ms=start,
                        end_ms=end,
                        status="failed",
                        error=error_code(exc),
                        remaining_until_ms=now,
                    )
                )
                raise
        pos = limit


def run_cycle(
    get,
    devices,
    profiles,
    *,
    now,
    retention,
    overlap,
    window,
    database=connect,
    log=print,
):
    if not (0 < window <= DAY and 0 <= overlap < window and window <= retention):
        raise ValueError("invalid_sync_durations")
    failures = 0
    for device in devices:
        if not isinstance(profiles.get(device.get("profile")), dict):
            failures += 1
            log(
                dict(
                    area=device["area"],
                    status="device_failed",
                    error="missing_device_model",
                )
            )
    climate = climate_devices(devices, profiles)
    if not climate:
        raise ValueError("no_climate_devices")
    for device, model in climate:
        try:
            with database() as db:
                sync_device(
                    db, get, device, model, now, retention, overlap, window, log
                )
        except Exception as exc:
            failures += 1
            log(
                dict(area=device["area"], status="device_failed", error=error_code(exc))
            )
    return failures == 0


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--retention-days", type=int, default=7)
    cli.add_argument("--overlap-minutes", type=int, default=15)
    args = cli.parse_args()
    reader = Reader()

    def get(path):
        reader.sign_in()
        return reader.cloud.get(path)

    ok = run_cycle(
        get,
        *sensors.load_registry(),
        now=time.time_ns() // 1_000_000,
        retention=args.retention_days * DAY,
        overlap=args.overlap_minutes * MINUTE,
        window=360 * MINUTE,
        log=lambda row: print(json.dumps(row, ensure_ascii=False), flush=True),
    )
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(
            json.dumps({"status": "failed", "error": error_code(exc)}), file=sys.stderr
        )
        sys.exit(1)
