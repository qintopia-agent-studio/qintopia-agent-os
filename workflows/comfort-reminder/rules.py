"""Incremental, report-time candidate selection for Erhua's silent comfort workflow."""

from collections import deque
from math import isfinite

FIREPLACE = "一楼壁炉区"
SUNROOM = "三楼晴窗山房"
MINUTE = 60_000
BATCH = 15 * MINUTE
# qintopia-erhua-comfort-delivery.timer 在每分钟第 10 秒轮询。
LAST_POLL = BATCH - MINUTE + 10_000
READING_MAX_AGE = 30 * MINUTE
HOUR = 60 * MINUTE
MAX_GAP = 20 * MINUTE
TREND_WINDOW = 30 * MINUTE
DEFAULTS = {FIREPLACE: (20, 30, 90), SUNROOM: (24, 30, 90)}


def comfortable(area, temperature, policy):
    return temperature <= policy["high"] and (
        temperature > policy["low"]
        or (area == SUNROOM and temperature == policy["low"])
    )


def day_start(tick):
    return tick - (tick + 8 * HOUR) % (24 * HOUR)


def default_cycle(area, last=None):
    low, high, minutes = DEFAULTS[area]
    return dict(low=low, high=high, minutes=minutes, version=None, last=last)


def due_at(cycle):
    # 回执未知只防重，不冒充舒适投递，也不把提前邀请算成首次。
    return max(cycle["last"] or 0, cycle.get("uncertain") or 0) + (
        cycle["minutes"] * MINUTE
    )


def reading_is_fresh(reported_ms, now):
    return 0 <= now - reported_ms <= READING_MAX_AGE


def in_local_window(ms, window):
    """Half-open Beijing clock interval, including intervals spanning midnight."""
    minute = (ms // MINUTE + 8 * 60) % 1440
    start, end = window
    if not (0 <= start < 1440 and 0 <= end <= 1440):
        raise ValueError("无效的北京时间窗口")
    if start > end:
        return minute >= start or minute < end
    return start <= minute < end


def sustained(chain):
    first_ms, first_value = chain[0]
    last_ms, last_value = chain[-1]
    if last_ms - first_ms < 5 * MINUTE or round(last_value - first_value, 5) < 0.5:
        return False
    # Repeated bursts of the same value, or changes within a single minute, don't
    # establish a sustained rise.
    last_rise_minute = None
    previous = first_value
    for ms, value in chain:
        if value > previous:
            minute = ms // MINUTE
            if last_rise_minute is not None and minute != last_rise_minute:
                return True
            last_rise_minute = minute
        previous = value
    return False


def update_temperatures(state, area, temps, daylight, *, archive=False):
    chain = deque(state.get("chain", []))
    recent = deque(state.get("recent", []))
    peak = state.get("peak")
    signal = None
    for ms, value in temps:
        previous = recent[-1] if recent else None
        if previous and ms - previous[0] > MAX_GAP:
            chain.clear()
            recent.clear()
            state.pop("pending", None)
            previous = None
        if previous and value < previous[1]:
            chain.clear()
            if not archive:
                state.pop("pending", None)
                signal = None
        chain.append([ms, value])
        recent.append([ms, value])
        while ms - chain[0][0] > TREND_WINDOW:
            chain.popleft()
        while ms - recent[0][0] > HOUR:
            recent.popleft()

        if peak is not None:
            if value >= peak[1]:
                peak = [ms, value]
            elif ms - peak[0] >= HOUR and round(peak[1] - value, 5) >= 2:
                peak = None
                state.pop("pending", None)

        if peak is not None:
            continue
        if area == SUNROOM and not (
            previous and previous[1] <= 20 < value and in_local_window(ms, daylight)
        ):
            continue
        if sustained(chain):
            peak = [ms, value]
            signal = {
                "kind": "warming" if area == FIREPLACE else "sun",
                "start_ms": chain[0][0],
                "start_temperature": chain[0][1],
                "reported_ms": ms,
                "temperature": value,
            }
    state["peak"] = peak
    state["chain"] = list(chain)
    state["recent"] = list(recent)
    return signal


def break_continuity(state):
    """Discard evidence spanning a coverage, device or processing discontinuity."""
    for key in ("chain", "recent", "pending"):
        state.pop(key, None)


def evaluate(
    state, area, tick, rows, *, quiet, daylight=(480, 1020), cycle=None, archive=False
):
    """Advance one area through [tick-15m, tick), returning at most one candidate.

    All state fits in JSON. The caller commits it with the candidate and the batch
    cursor. A gap in processed batches breaks trend continuity.
    """
    if area not in (FIREPLACE, SUNROOM) or type(tick) is not int or tick % BATCH:
        raise ValueError("需要正式区域名和整刻钟批次")
    if cycle is None and not archive:
        cycle = default_cycle(area)
    quiet_now = in_local_window(tick, quiet)
    last_tick = state.get("last_tick")
    if last_tick is not None:
        if tick <= last_tick:
            return None
        if tick - last_tick > BATCH:
            break_continuity(state)
    state["last_tick"] = tick
    temps = {}
    humidities = {}
    for ms, code, value in rows:
        if not tick - BATCH <= ms < tick or value is None:
            continue
        if code not in ("temp_current", "humidity_value"):
            continue
        value = float(value)
        if not isfinite(value):
            continue
        target = temps if code == "temp_current" else humidities
        if ms in target and target[ms] != value:
            raise ValueError("同一区域同一指标在同一时刻出现冲突")
        target[ms] = value

    pending = state.get("pending")
    if quiet_now or (pending and tick > pending["since"] + TREND_WINDOW):
        state.pop("pending", None)
    if not temps:
        return None
    signal = update_temperatures(
        state, area, sorted(temps.items()), daylight, archive=archive
    )
    reported_ms, temperature = state["recent"][-1]
    last_draft = state.get("last_draft_tick")
    if quiet_now or (
        cycle is None and last_draft is not None and tick - last_draft < HOUR
    ):
        return None

    pending = state.get("pending")
    if signal and (
        in_local_window(signal["reported_ms"], quiet)
        or (area == SUNROOM and temperature <= 20)
        or temperature <= signal["start_temperature"]
    ):
        signal = None
    if cycle is not None:
        if pending and not signal:
            signal = pending["signal"]
            if signal and (
                temperature <= signal["start_temperature"]
                or area == SUNROOM
                and (temperature <= 20 or not in_local_window(reported_ms, daylight))
            ):
                signal = None
        state.pop("pending", None)
        if cycle.get("uncertain") and (
            cycle["uncertain"] + cycle["minutes"] * MINUTE > tick + LAST_POLL
        ):
            return None
        if comfortable(area, temperature, cycle):
            if cycle["last"] is not None and due_at(cycle) > tick + LAST_POLL:
                return None
            kind = "first" if cycle["last"] is None else "repeat"
        elif signal and temperature <= cycle["high"]:
            kind = signal["kind"]
        else:
            return None
    else:
        # 仅供原逐区审核样例回放，保留旧候选与“再观察”口径。
        if pending and pending["signal"] is None and temperature < 22:
            state.pop("pending")
            pending = None
        if signal:
            kind = signal["kind"]
        elif pending:
            kind = "observe"
            signal = pending["signal"]
        elif temperature >= 22:
            kind = "aside"
        else:
            return None
    # Keep the model's evidence compact even when a sensor repeats the same value
    # five times per burst. Each reading carries its own source timestamp.
    recent = state["recent"]
    humidity_ms = max(humidities, default=None)
    return {
        "area": area,
        "tick": tick,
        "kind": kind,
        "temperature": temperature,
        "reported_ms": reported_ms,
        "humidity": humidities.get(humidity_ms),
        "humidity_reported_ms": humidity_ms,
        "last_draft_tick": last_draft,
        **({"cycle": cycle} if cycle else {}),
        "trend": {
            "start_ms": recent[0][0],
            "start_temperature": recent[0][1],
            "min_temperature": min(value for _, value in recent),
            "max_temperature": max(value for _, value in recent),
        },
        "signal": signal,
    }


def apply_decision(state, candidate, decision):
    """Apply a validated model decision only to the current batch's evidence."""
    if state.get("last_tick") != candidate["tick"]:
        raise ValueError("候选与当前批次不一致")
    choice = decision["choice"]
    if choice not in ("值得招呼", "再观察", "略过"):
        raise ValueError("未知判断")
    if choice == "值得招呼":
        state["last_draft_tick"] = candidate["tick"]
    if choice == "再观察":
        if "pending" not in state:
            state["pending"] = {
                "since": candidate["tick"],
                "signal": candidate["signal"],
            }
    else:
        state.pop("pending", None)
