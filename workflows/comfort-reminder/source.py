"""Read a consistent quarter-hour snapshot of the existing climate archive."""

from __future__ import annotations

import math
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "mcp/qintopia-sensors"))
import history_query
import history_store
import sensors

BATCH_MS = 15 * history_store.MINUTE
CRON_DELAY_MS = 3 * history_store.MINUTE
WAIT_SECONDS = 60
AREAS = ("一楼壁炉区", "三楼晴窗山房")
# These are archive/registry labels. Colloquial user input is resolved by the Skill.
LABELS = {
    label: area
    for area, labels in (
        (AREAS[0], ("一楼壁炉区", "1楼壁炉区")),
        (AREAS[1], ("三楼晴窗山房", "3楼晴窗山房", "3楼活动区", "三楼活动区")),
    )
    for label in labels
}


@dataclass
class Batch:
    rows: list
    status: str = "complete"
    device: str | None = None
    as_of_ms: int | None = None


def connect():
    return history_store.connect(readonly=True)


def registered_devices():
    devices, profiles = sensors.load_registry()
    bindings = defaultdict(list)
    for device, model in history_store.climate_devices(devices, profiles):
        area = LABELS.get(device["area"])
        if area and "temp_current" in model:
            bindings[area].append(device["device_id"])
    if any(len(bindings[area]) != 1 for area in AREAS):
        raise ValueError("每个提醒区域需要在当前注册表中恰好绑定一台温度设备。")
    return {area: bindings[area][0] for area in AREAS}


def now_ms():
    return time.time_ns() // 1_000_000


def current_tick():
    now = now_ms()
    return now - now % BATCH_MS


def read_batch(pg, tick, *, mode="replay", devices=None, wait_seconds=0):
    if type(tick) is not int or tick <= 0 or tick % BATCH_MS:
        raise ValueError("批次须对齐北京时间刻钟。")
    if mode not in ("shadow", "replay", "as_of"):
        raise ValueError("unknown_mode")
    now = now_ms()
    live = mode == "shadow"
    if live and (devices is None or tick != now - now % BATCH_MS):
        raise ValueError("静默运行只接受当前刚结束的批次，并需要当前设备绑定。")
    if not 0 <= wait_seconds <= 120 or (wait_seconds and not live):
        raise ValueError("只有当前静默批次可短暂等待采集，最长 120 秒。")
    if mode == "as_of":
        # The installed cron starts three minutes after the tick and can wait one
        # minute for both collectors. Reconstruct its first complete snapshot.
        initial = tick + CRON_DELAY_MS

        def snapshot(seconds):
            return _read_snapshot(pg, tick, True, devices, initial + seconds * 1000)

        first = snapshot(0)
        if all(b.status != "incomplete" for b in first.values()):
            return first
        final = snapshot(WAIT_SECONDS)
        if any(b.status == "incomplete" for b in final.values()):
            return final
        # Find the first two-second poll at which both areas were covered.
        for delay in range(2, WAIT_SECONDS, 2):
            seen = snapshot(delay)
            if all(b.status != "incomplete" for b in seen.values()):
                return seen
        return final
    deadline = time.monotonic() + min(wait_seconds, (tick + BATCH_MS - now) / 1000)
    while True:
        batches = _read_snapshot(pg, tick, live, devices)
        remaining = min(
            deadline - time.monotonic(), (tick + BATCH_MS - now_ms()) / 1000
        )
        if remaining <= 0 or all(b.status != "incomplete" for b in batches.values()):
            return batches
        time.sleep(min(2, remaining))
        if now_ms() >= tick + BATCH_MS:
            return batches


def _read_snapshot(pg, tick, live, devices, as_of=None):
    start = tick - BATCH_MS
    # One statement fixes the PG snapshot for both the coverage and observation rows.
    data = pg.execute(
        """SELECT area,device_id,start_ms,end_ms,NULL::text,NULL::numeric,NULL::text
           FROM coverage WHERE area=ANY(%s) AND start_ms<%s AND end_ms>%s
             AND (%s::bigint IS NULL OR checked_at<=to_timestamp(%s::bigint/1000.0))
             AND (source='cloud' OR (NOT %s AND source LIKE 'csv:sha256:%%'))
           UNION ALL
           SELECT area,device_id,reported_ms,NULL,code,value,unit FROM observations
           WHERE area=ANY(%s) AND reported_ms>=%s AND reported_ms<%s
             AND (%s::bigint IS NULL OR inserted_at<=to_timestamp(%s::bigint/1000.0))
             AND (NOT %s OR (source='cloud'
                  AND inserted_at<=to_timestamp((reported_ms+%s)/1000.0)))""",
        (
            list(LABELS),
            tick,
            start,
            as_of,
            as_of,
            live,
            list(LABELS),
            start,
            tick,
            as_of,
            as_of,
            live,
            BATCH_MS,
        ),
    )
    coverage = defaultdict(list)
    readings = defaultdict(list)
    identities = defaultdict(set)
    bad_units = set()
    for label, device, ms, end, code, value, unit in data:
        area = LABELS[label]
        if live and devices is not None and devices.get(area) != device:
            continue
        identities[area].add(device)
        if end is not None:
            coverage[area].append((ms, end))
        else:
            measured = history_query.display_value(code, value, unit)
            if measured is not None and math.isfinite(measured):
                readings[area].append((ms, code, measured))
            elif code == "temp_current":
                bad_units.add(area)
    batches = {}
    for area in AREAS:
        devices_seen = identities[area]
        if len(devices_seen) > 1:
            batches[area] = Batch([], "ambiguous", as_of_ms=as_of)
            continue
        device = next(iter(devices_seen), None)
        edge = start
        for lo, hi in sorted(coverage[area]):
            if lo > edge:
                break
            edge = max(edge, hi)
        if edge < tick or area in bad_units:
            batches[area] = Batch(sorted(readings[area]), "incomplete", device, as_of)
        else:
            batches[area] = Batch(sorted(readings[area]), "complete", device, as_of)
    return batches
