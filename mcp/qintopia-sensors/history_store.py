"""Time, area and PostgreSQL contracts shared by collection, import and query."""

import os
from datetime import date, datetime, time, timedelta
from pathlib import Path

import sensors

CODES = ("temp_current", "humidity_value")
MINUTE = 60_000
DAY = 1440 * MINUTE


def day_bounds(value, now=None):
    today = (now or datetime.now(sensors.BEIJING)).astimezone(sensors.BEIJING).date()
    day = today - timedelta(days=1) if value == "昨天" else date.fromisoformat(value)
    if value != "昨天" and day.isoformat() != value:
        raise ValueError("请填写 YYYY-MM-DD 北京日期。")
    start = int(datetime.combine(day, time.min, sensors.BEIJING).timestamp()) * 1000
    return day.isoformat(), start, start + DAY


def connect(*, readonly=False):
    import psycopg

    dsn = os.environ.get("SENSOR_HISTORY_DSN")
    if not dsn:
        dsn = (
            (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "history-dsn")
            .read_text()
            .strip()
        )
    return psycopg.connect(
        dsn,
        autocommit=True,
        connect_timeout=5,
        options="-c search_path=qintopia_environment,pg_catalog"
        + (" -c default_transaction_read_only=on" if readonly else ""),
    )


def climate_devices(devices, profiles):
    return [
        (d, model)
        for d in devices
        if isinstance(model := profiles.get(d.get("profile")), dict)
        and any(c in model for c in CODES)
    ]


def area_windows(device, start, end):
    """Optional chronological relocations specify the area effective at each instant."""
    history = device.get("history_areas")
    if history is None:
        return [(device["area"], start, end)]
    if not history or history[-1]["area"] != device["area"]:
        raise ValueError("history_area_mismatch")
    result = []
    previous = None
    for i, binding in enumerate(history):
        since = binding["from_ms"]
        if (
            type(since) is not int
            or (previous is not None and since <= previous)
            or not binding["area"]
        ):
            raise ValueError("invalid_history_areas")
        until = history[i + 1]["from_ms"] if i + 1 < len(history) else end
        if max(start, since) < min(end, until):
            result.append((binding["area"], max(start, since), min(end, until)))
        previous = since
    if not result or result[0][1] != start:
        raise ValueError("missing_historical_area")
    return result


def lock_device(db, device_id):
    return db.execute(
        "SELECT pg_try_advisory_lock(hashtextextended(%s, 12981))", (device_id,)
    ).fetchone()[0]


def write_rows(db, rows, source):
    # Rows include duplicates from overlapping pages, including contradictory readings.
    # Keep the first report, record each distinct conflicting raw value once.
    with db.cursor() as cur:
        cur.executemany(
            """INSERT INTO observations
            (device_id,code,reported_ms,area,raw_value,value,unit,source)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (device_id,code,reported_ms) DO UPDATE
            SET value=EXCLUDED.value,unit=EXCLUDED.unit,
                source=CASE WHEN observations.source=EXCLUDED.source THEN observations.source
                            ELSE observations.source || '+' || EXCLUDED.source END
            WHERE observations.unit IS NULL AND EXCLUDED.unit IS NOT NULL
              AND observations.raw_value=EXCLUDED.raw_value AND observations.area=EXCLUDED.area""",
            [(*r, source) for r in rows],
        )
        cur.executemany(
            """INSERT INTO conflicts
            (device_id,code,reported_ms,existing_raw,incoming_raw,source)
            SELECT device_id,code,reported_ms,raw_value,%s,%s FROM observations
            WHERE device_id=%s AND code=%s AND reported_ms=%s AND raw_value<>%s
            ON CONFLICT DO NOTHING""",
            [
                (raw, source, device, code, ms, raw)
                for device, code, ms, _, raw, _, _ in rows
            ],
        )


def cover(db, device, area, start, end, source):
    db.execute(
        """INSERT INTO coverage (device_id,area,start_ms,end_ms,source)
                  VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
        (device, area, start, end, source),
    )
