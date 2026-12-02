"""Per-metric evidence for comparing the two rooms at the same instant."""

import math

import rules


def snapshot(state, batch, tick, contiguous):
    archive = state.setdefault("comparison", {})
    if batch.status == "ambiguous" or (
        batch.device and archive.get("device") not in (None, batch.device)
    ):
        archive.clear()
    if batch.device:
        archive["device"] = batch.device
    visible = {"coverage": batch.status}
    for name, code in (("temperature", "temp_current"), ("humidity", "humidity_value")):
        metric = archive.setdefault(name, {})
        previous = metric.get("latest")
        recent = metric.get("recent", [])
        uncertain = metric.get("uncertain", False) or not contiguous
        incomplete = batch.status != "complete"
        readings = sorted(
            (ms, float(value))
            for ms, kind, value in batch.rows
            if kind == code
            and tick - rules.BATCH <= ms < tick
            and value is not None
            and math.isfinite(value)
        )
        for ms, value in readings:
            if previous and ms - previous[0] > rules.MAX_GAP:
                metric["last_gap"] = {
                    "from_ms": previous[0],
                    "to_ms": ms,
                    "coverage_known": not (uncertain or incomplete),
                }
                recent = []
            if uncertain or incomplete:
                recent = []
            previous = [ms, value]
            recent.append(previous)
            uncertain = incomplete
        metric["latest"] = previous
        metric["uncertain"] = uncertain or incomplete
        recent = [p for p in recent if tick - p[0] <= rules.HOUR]
        metric["recent"] = recent
        seen = {
            "latest": {"reported_ms": previous[0], "value": previous[1]}
            if previous
            else None,
            "reported_in_batch": bool(readings),
            "last_gap": metric.get("last_gap"),
            "open_gap": None,
        }
        if previous and tick - previous[0] > rules.MAX_GAP:
            seen["open_gap"] = {
                "from_ms": previous[0],
                "to_ms": tick,
                "coverage_known": not metric["uncertain"],
            }
        if recent:
            seen["trend"] = {
                "start_ms": recent[0][0],
                "start_value": recent[0][1],
                "end_ms": recent[-1][0],
                "end_value": recent[-1][1],
                "min": min(value for _, value in recent),
                "max": max(value for _, value in recent),
            }
        visible[name] = seen
    return visible
