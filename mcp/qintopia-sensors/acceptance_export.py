#!/usr/bin/env python3
"""Reconcile the verified 2026-11-28 Tuya export; optional controlled, scoped repair."""

import argparse
import csv
import hashlib
import io
import json
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sensors
from collect_history import numeric, scaled
from history_query import spans
from history_store import (
    CODES,
    area_windows,
    climate_devices,
    connect,
    cover,
    day_bounds,
    lock_device,
    write_rows,
)

DIGEST = "e76bf5fb882eebc440de56c0a1d5ff2ccfa7c8e2ebc2873399d66a239a5fef71"
SOURCE = "csv:sha256:" + DIGEST
DATE = "2026-11-28"
EXPECTED = {"一楼壁炉区": 843, "三楼活动区": 885}
HEADERS = [
    "区域",
    "设备上报时间（北京时间）",
    "上报时间戳（毫秒）",
    "指标",
    "数值",
    "单位",
    "涂鸦功能点",
    "涂鸦原始整数",
]


def read_export(path, devices, profiles, binding):
    raw_data = path.read_bytes()
    if hashlib.sha256(raw_data).hexdigest() != DIGEST:
        raise ValueError("unexpected_export_digest")
    _, start, end = day_bounds(DATE)
    registry = climate_devices(devices, profiles)
    if set(binding) != set(EXPECTED) or len(set(binding.values())) != len(EXPECTED):
        raise ValueError("require_historical_device_binding")
    resolved = {}
    for area, did in binding.items():
        matches = [
            (d, m, w[0][0])
            for d, m in registry
            if (w := area_windows(d, start, end))
            and len(w) == 1
            and sensors.lookup_key(w[0][0]) == sensors.lookup_key(area)
        ]
        if len(matches) != 1 or matches[0][0]["device_id"] != did:
            raise ValueError("historical_device_mismatch")
        resolved[area] = matches[0]
    reader = csv.DictReader(io.StringIO(raw_data.decode("utf-8-sig")))
    if reader.fieldnames != HEADERS:
        raise ValueError("unexpected_export_format")
    records = {}
    for row in reader:
        d, model, area = resolved[row["区域"]]
        code, ms = row["涂鸦功能点"], int(row["上报时间戳（毫秒）"])
        raw = numeric(row["涂鸦原始整数"])
        unit = row["单位"]
        value = scaled(raw, model[code])
        instant = datetime.fromisoformat(row["设备上报时间（北京时间）"])
        if (
            code not in CODES
            or not start <= ms < end
            or instant.utcoffset() != sensors.BEIJING.utcoffset(None)
            or round(instant.timestamp() * 1000) != ms
            or value != Decimal(row["数值"])
            or unit != {"temp_current": "℃", "humidity_value": "%"}[code]
        ):
            raise ValueError("invalid_export_reading")
        key = (d["device_id"], code, ms)
        if key in records:
            raise ValueError("duplicate_export_key")
        records[key] = (area, raw, value, unit)
    for area, n in EXPECTED.items():
        for code in CODES:
            if sum(k[:2] == (binding[area], code) for k in records) != n:
                raise ValueError("export_count_mismatch")
    return records


def reconcile(db, records, binding, apply=False):
    _, start, end = day_bounds(DATE)
    with db.transaction():
        if apply:
            for did in sorted(binding.values()):
                if not lock_device(db, did):
                    raise ValueError("collector_busy")
        elif db.autocommit:
            db.execute("SET TRANSACTION READ ONLY")
        stored = {
            tuple(row[:3]): tuple(row[3:])
            for row in db.execute(
                """SELECT
            device_id,code,reported_ms,area,raw_value,value,unit FROM observations
            WHERE device_id=ANY(%s) AND reported_ms>=%s AND reported_ms<%s""",
                (list(binding.values()), start, end),
            )
        }
        missing = records.keys() - stored.keys()
        extras = stored.keys() - records.keys()
        differing = {
            k for k in records.keys() & stored.keys() if records[k] != stored[k]
        }
        unknown = {
            k
            for k in differing
            if records[k][:2] == stored[k][:2] and stored[k][2:] == (None, None)
        }
        result = dict(
            missing=len(missing),
            extra=len(extras),
            different=len(differing),
            total=len(records),
        )
        if apply:
            if extras or differing - unknown:
                raise ValueError("stored_export_disagreement")
            repairs = missing | unknown
            affected = {k[0]: records[k][0] for k in repairs}
            for did, area in affected.items():
                floor = db.execute(
                    "SELECT cloud_floor_ms FROM progress WHERE device_id=%s", (did,)
                ).fetchone()
                coverage = db.execute(
                    """SELECT start_ms,end_ms,source FROM coverage
                    WHERE device_id=%s AND area=%s AND start_ms<%s AND end_ms>%s
                    AND source IN ('cloud','expired')""",
                    (did, area, end, start),
                ).fetchall()
                evidence = spans(start, end, coverage, floor[0] if floor else 0)
                if any(state == "pending" for _, _, state in evidence):
                    raise ValueError("cloud_window_unchecked")
            write_rows(db, [(*k, *records[k]) for k in sorted(repairs)], SOURCE)
            for did, area in affected.items():
                cover(db, did, area, start, end, SOURCE)
            result.update(added=len(missing), unit_confirmed=len(unknown))
        return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("csv", type=Path)
    cli.add_argument(
        "--bindings",
        type=Path,
        required=True,
        help="现场核实的历史区域到登记设备 ID 的 JSON 映射",
    )
    cli.add_argument(
        "--apply", action="store_true", help="云端已过期或只剩部分时补齐指定日期"
    )
    args = cli.parse_args()
    bindings = json.loads(args.bindings.read_text())
    records = read_export(args.csv, *sensors.load_registry(), bindings)
    with connect(readonly=not args.apply) as db:
        result = reconcile(db, records, bindings, args.apply)
    print(json.dumps(result))
    return (
        0
        if args.apply or not any(result[k] for k in ("missing", "extra", "different"))
        else 1
    )


if __name__ == "__main__":
    sys.exit(main())
