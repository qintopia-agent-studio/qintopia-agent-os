"""Source-grounded times, with clock-only dates anchored to first creation."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class TimeResolution:
    expression: str
    date_text: str = ""
    time_text: str = ""
    anchor: str = ""
    timezone: str = "Asia/Shanghai"
    state: str = "needs_confirmation"
    reason: str = "missing_time"
    start_time: str = ""
    approximate: bool = False

    def to_dict(self):
        return asdict(self)


_DATE = re.compile(r"(?<!\d)(?<!\d:)(?<!\d：)(?:(\d{4})[-/.年])?(\d{1,2})[-/.月](\d{1,2})(?:日|号)?(?![\d:：])(?!\s*(?:个?[人组]|位|名|小时|分钟))")
_RELATIVE = re.compile(r"大后天|后天|明天|明日|明晚|明早|明晨|今晚|今天|今日|下周[一二三四五六日天]|(?:本周|这周|周|星期)[一二三四五六日天]")
_CLOCK = re.compile(
    r"(?<!\d)(?:(凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|今晚|明晚|明早|明晨|晚)\s*)?"
    r"(?:([01]?\d|2[0-3])[:：]([0-5]\d)|([零一二两三四五六七八九十]{1,3}|\d{1,2})[ \t]*点"
    r"(?:[ \t]*(半|[零一二两三四五六七八九十]{1,3}|\d{1,2}))?)(?!\d)"
)
_APPROX_BEFORE = re.compile(r"(?:大约|约|大概|差不多)\s*(?:在\s*)?$")
_APPROX_AFTER = re.compile(r"\s*(?:分|钟)?\s*(?:左右|前后|上下|多)")
_DOTTED_CLOCK = re.compile(r"((?:凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|今晚|明晚|明早|明晨)\s*\d{1,2})[.．]([0-9]{2})(?![\d.．日号])")
# An unparsed date is not an absent date. Do not silently turn these expressions
# into the creation day when the model extracts only their clock fragment.
_UNSUPPORTED_DATE = re.compile(
    r"昨天|昨日|昨晚|前天|前日|(?:上|下|这|本)(?:周|星期)|"
    r"(?:上|下|这|本)个(?:星期|周|月)|(?:周|星期)末|(?:上|下|本|这)月|"
    r"月[底末初中]|[上下]旬|[今明去后]年|\d{1,2}月|\d{1,2}[日号](?!楼|房|门|线)|"
    r"(?:日期|时间|日程)\s*[:：]?\s*(?:待定|待确认|另行通知)"
)
_DAY_OFFSETS = {"今天": 0, "今日": 0, "今晚": 0, "明天": 1, "明日": 1, "明晚": 1, "明早": 1, "明晨": 1, "后天": 2, "大后天": 3}
_WEEKDAYS = {v: i for i, v in enumerate("一二三四五六日")}
_WEEKDAYS["天"] = 6


def _number(text):
    if text.isdigit():
        return int(text)
    digits = dict(zip("零一二三四五六七八九", range(10)))
    digits["两"] = 2
    if text in digits:
        return digits[text]
    if "十" in text and text.count("十") == 1:
        left, right = text.split("十")
        if (not left or left in digits) and (not right or right in digits):
            return digits.get(left, 1) * 10 + digits.get(right, 0)
    return None


def _relative_day(text, anchor):
    if text in _DAY_OFFSETS:
        delta = _DAY_OFFSETS[text]
    else:
        delta = _WEEKDAYS[text[-1]] - anchor.weekday()
        if text.startswith("下周"):
            delta += 7
        elif not text.startswith(("本周", "这周")):
            delta %= 7
    return anchor + timedelta(days=delta)


def _clock_notation(text):
    # Only an explicit daypart disambiguates 7.30 as a clock. Keep bare month/day
    # and dotted calendar dates intact. Replacement preserves source span offsets.
    return _DOTTED_CLOCK.sub(r"\1:\2", text)


def _relative_matches(text, anchor):
    days = {}
    for match in _RELATIVE.finditer(text):
        label = match.group(0)
        key = _relative_day(label, anchor).date() if anchor else _DAY_OFFSETS.get(label, label)
        # Preserve evening evidence when synonymous labels share the same day.
        if key not in days or label in {"今晚", "明晚"}:
            days[key] = match
    return list(days.values())


def _selection_issue(source, expression, date_part, creation_day, approximate=False):
    """Check quote boundaries, without selecting or ranking other activity clocks."""
    start = source.index(expression)
    end = start + len(expression)
    if source.find(expression, end) != -1:
        return "ambiguous_evidence_span"
    left = source[max(0, start - 80):start]
    right = source[end:end + 32]
    window = _clock_notation(left + expression + right)
    for clock in _CLOCK.finditer(window):
        if clock.start() < len(left) < clock.end():
            # A separate date span may carry the exact omitted qualifier (明早/明晚).
            qualifier = left[clock.start():].strip()
            # Approximate selections also validate the actual source prefix below.
            if not (approximate and qualifier == clock.group(1)) and (qualifier != date_part or not date_part):
                return "incomplete_clock_evidence"
        if clock.start() < len(left) + len(expression) < clock.end():
            return "incomplete_clock_evidence"
    if re.search(r"(?:每天|每日|每周|每星期)[一二三四五六日天]?\s*$", left):
        return "multiple_occurrences"
    if re.search(r"(?:[-–—‑~～至到或])\s*$", left) or re.match(r"\s*或", right):
        return "incomplete_clock_evidence"
    if creation_day:
        # A calendar cue in the activity heading or the current line prevents
        # a silent creation-day default; never derive a replacement day from it.
        heading = source.partition("\n")[0][:160] if "\n" in source[:start] else ""
        prefix = left.rsplit("\n", 1)[-1]
        context = _clock_notation(heading + "\n" + prefix)
        if _DATE.search(context) or _RELATIVE.search(context) or _UNSUPPORTED_DATE.search(context):
            return "missing_date_evidence"
    return ""


_DAYPART = re.compile(r"凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|今晚|明晚|明早|明晨|晚(?!饭|餐)")
_PUBLICATION = re.compile(r"(?:^|(?<=[，,。；;\n]))\s*(?:" + _RELATIVE.pattern + r"|" + _DATE.pattern + r")\s*发布\s*[，,。；;\n]\s*")
_TIME_MODIFIER = re.compile(r"大约|约|大概|差不多|左右|前后|上下|多|待定|待确认|二选一")


def activity_time_signature(body):
    """Compare source facts, not model-selected timestamps, within a known thread."""
    text = _clock_notation("".join(body.split()))
    tokens = []
    for pattern in (_CLOCK, _DATE, _RELATIVE, _DAYPART, _TIME_MODIFIER):
        tokens.extend(match.group() for match in pattern.finditer(text))
        text = pattern.sub(" ", text)
    text = re.sub(r" (?:(?:分|钟)\s*)?(?:开始|集合|开场)?", " ", text)
    text = re.sub(r"(?:活动)?(?:时间|日期)[:：]?|[\s，,。；;：:]", "", text)
    return text, tokens


def _clock_context(source, expression):
    """Check the source around the selected clock, even for a short model quote."""
    match = _CLOCK.search(_clock_notation(expression))
    if not match or expression not in source:
        return False, "", ""
    offset = source.index(expression)
    start = offset + match.start() + len(match.group(1) or "")
    left = _PUBLICATION.sub(" ", source[:start])
    right = source[offset + match.end():]
    before = re.sub(r"(?:" + _DAYPART.pattern + r")\s*$", "", left)
    approximate = bool(_APPROX_BEFORE.search(before) or _APPROX_BEFORE.search(left) or _APPROX_AFTER.match(right))
    after = re.sub(r"^\s*(?:分|钟)?\s*(?:左右|前后|上下|多)?\s*", "", right)
    if after.startswith("刻"):
        return approximate, left, "unsupported_clock"
    if (re.search(r"(?:或(?:者)?|还是|备选|[/／、])\s*(?:大?约)?\s*$", before)
            or re.match(r"(?:开始|集合|开场)?[\s,，、；;]*(?:或|还是|待定|再定|备选|[/／])", after)
            or re.search(r"二选一|时间\s*[:：]?\s*待(?:定|确认)", source)
            or re.match(r"、\s*(?:约)?(?:晚上|晚)?[\d零一二两三四五六七八九十]+[点:：]", after)):
        return approximate, left, "ambiguous_clock"
    role = _DAYPART.sub("", _APPROX_BEFORE.sub("", before)).strip()
    if (re.search(r"(?:报名截止|截止报名|发布于|结束时间)\s*[:：]?\s*$", role)
            or re.match(r"(?:截止|发布|结束|散场)", after)
            or re.search(r"(?:之后|随后|然后|第二场|饭后|聚餐后|火锅后|吃完饭|再玩|再看)", left)
            or re.search(r"(?:聚餐|拼饭|火锅|吃饭|晚饭|晚餐)[，,、；。\n]\s*(?:狼人杀|看电影|观影|桌游|游戏|唱歌)", left)):
        return approximate, left, "not_first_activity"
    for earlier in _CLOCK.finditer(_clock_notation(left)):
        between = left[earlier.end():]
        if re.match(r"\s*(?:分)?(?:左右)?(?:截止|发布)", between) or re.search(r"报名截止\s*$", left[:earlier.start()]):
            continue
        if approximate or re.search(r"集合|开场|开始|出发|吃饭|开饭|聚餐|火锅|观影", between):
            return approximate, left, "not_first_activity"
    return approximate, left, ""


def display_start_time(start_time: str, approximate: bool) -> str:
    if approximate and " " in start_time:
        date, clock = start_time.rsplit(" ", 1)
        return f"{date} 约 {clock}"
    return start_time


def resolve_time(expression, *, anchor: datetime | None, timezone: str,
                 source: str = "", facts: dict | None = None) -> TimeResolution:
    """Resolve source dates locally; a grounded model selection may disambiguate AM/PM.

    Without a model selection, retain the conservative single-occurrence rules.
    Missing year or date uses the anchor's year or day, never the next future occurrence.
    """
    expression = str(expression or "").strip()
    base = dict(expression=expression, anchor=anchor.isoformat() if anchor else "", timezone=timezone)

    def pending(reason, **parts):
        return TimeResolution(**base, reason=reason, **parts)

    zone = ZoneInfo(timezone)
    local_anchor = (anchor.astimezone(zone) if anchor.tzinfo else anchor.replace(tzinfo=zone)) if anchor else None
    text = expression
    # Older responses did not distinguish a selected activity from an arbitrary
    # clock fragment, so keep the full-source safeguards for that contract.
    approximate, clock_prefix, issue = _clock_context(source or expression, expression)
    legacy_facts = facts is not None
    selected_clock = None
    if facts is not None:
        if expression and expression not in source:
            return pending("ungrounded_time_expression")
        if not isinstance(facts, dict) or set(facts) - {"date_text", "time_text", "clock_24h"}:
            return pending("invalid_time_facts")
        parts = [facts.get(k, "") for k in ("date_text", "time_text")]
        if any(not isinstance(v, str) or len(v) > 160 or (v and v not in source) for v in parts):
            return pending("ungrounded_time_facts")
        # Facts may provide a date from another line, but never override explicit
        # evidence in the extracted expression (e.g. a multiple-day range).
        date_part, time_part = parts
        if "clock_24h" in facts:
            legacy_facts = False
            selected_clock = facts["clock_24h"]
            if selected_clock == "" and not approximate:
                return pending("unconfirmed_activity_time", date_text=date_part, time_text=time_part)
            if (not isinstance(selected_clock, str)
                    or selected_clock and not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", selected_clock)):
                return pending("invalid_clock", date_text=date_part, time_text=time_part)
            if not time_part or time_part not in expression:
                return pending("missing_clock_evidence", date_text=date_part, time_text=time_part)
        # Keep the original quote for grounding and audit. A standalone publication
        # clause is not evidence for either the activity date or its daypart.
        activity_quote = expression
        if selected_clock is not None and _PUBLICATION.search(source):
            activity_source = _PUBLICATION.sub(" ", source)
            if date_part and date_part not in activity_source:
                return pending("conflicting_time_evidence", date_text=date_part, time_text=time_part)
            activity_quote = _PUBLICATION.sub(" ", expression)
            if activity_quote != expression and not date_part and not (
                _RELATIVE.search(activity_quote) or _DATE.search(_clock_notation(activity_quote))
            ):
                return pending("missing_date_evidence")
        text = " ".join(v for v in [date_part if date_part not in activity_quote else "", activity_quote,
                                   time_part if time_part not in expression else ""] if v)
    if issue:
        return pending(issue)
    if legacy_facts:
        source_dates = {m.group(0) for m in _DATE.finditer(_clock_notation(source))}
        source_relative_dates = _relative_matches(source, local_anchor)
        if len(source_dates) > 1 or len(source_relative_dates) > 1:
            return pending("multiple_dates")
        if re.search(r"\d\s*(?:到|至|[-~～—–])\s*\d+\s*(?:日|号)|每天|每日|每周", source):
            return pending("multiple_occurrences")
    if not text:
        return pending("missing_time")
    if len(text) > 512:
        return pending("unsupported_time")
    if re.search(r"\d\s*(?:到|至|[-~～—–])\s*\d+\s*(?:日|号)|每天|每日|每周", text):
        return pending("multiple_occurrences")
    clock_text = _clock_notation(text)
    dates = list(_DATE.finditer(clock_text))
    relatives = _relative_matches(text, local_anchor)
    evidence = source if legacy_facts else text
    # In legacy responses the full source can recover omitted dates/dayparts.
    if legacy_facts:
        dates = list(_DATE.finditer(_clock_notation(source)))
        relatives = _relative_matches(source, local_anchor)
    elif selected_clock is not None and date_part and not (
        _DATE.search(_clock_notation(date_part)) or _RELATIVE.search(date_part)
    ):
        # A date the model cited but we do not recognize is not an absent date.
        return pending("unsupported_date", date_text=date_part, time_text=time_part)
    dates = list({m.group(0): m for m in dates}.values())
    if len(dates) > 1 or len(relatives) > 1:
        return pending("multiple_dates")
    creation_day = not dates and not relatives
    if selected_clock is not None:
        issue = _selection_issue(source, expression, date_part, creation_day, approximate)
        if issue:
            return pending(issue, date_text=date_part, time_text=time_part)
    # A recognized month/day or weekday must not swallow an unsupported qualifier
    # such as "明年" or "昨天". Mask complete supported spans, then inspect the rest.
    date_remainder = _RELATIVE.sub(" ", _DATE.sub(" ", _clock_notation(evidence)))
    if _UNSUPPORTED_DATE.search(date_remainder):
        return pending("unsupported_date")
    date_text = (dates or relatives)[0].group(0) if not creation_day else ""
    try:
        if creation_day:
            if local_anchor is None:
                return pending("missing_anchor")
            day_value = local_anchor
        elif dates:
            year, month, day = dates[0].groups()
            if not year and local_anchor is None:
                return pending("missing_anchor", date_text=date_text)
            day_value = datetime(int(year) if year else local_anchor.year, int(month), int(day), tzinfo=zone)
        else:
            if local_anchor is None:
                return pending("missing_anchor", date_text=date_text)
            day_value = _relative_day(date_text, local_anchor)
        # Validate all original constraints, including source evidence omitted
        # by the model. Same-day grouping must not erase a conflicting "today"
        # beside an explicit date with a matching weekday in another week.
        for match in _DATE.finditer(_clock_notation(evidence)):
            year, month, day = match.groups()
            if not year and local_anchor is None:
                return pending("missing_anchor", date_text=date_text)
            evidence_day = datetime(int(year) if year else local_anchor.year, int(month), int(day), tzinfo=zone)
            if evidence_day.date() != day_value.date():
                return pending("conflicting_dates", date_text=date_text)
        for match in _RELATIVE.finditer(evidence):
            relative_text = match.group(0)
            if relative_text.startswith(("周", "星期")):
                agrees = _WEEKDAYS[relative_text[-1]] == day_value.weekday()
            else:
                agrees = local_anchor is not None and _relative_day(relative_text, local_anchor).date() == day_value.date()
            if not agrees:
                return pending("conflicting_dates", date_text=date_text)

    except ValueError:
        return pending("invalid_date", date_text=date_text)
    # Defaulting a date must not let a model-selected clock hide another source
    # occurrence, or choose a range's end as its start.
    clock_source = source if creation_day and legacy_facts else text
    clocks = list(_CLOCK.finditer(_clock_notation(clock_source)))
    clocks = list({m.group(0): m for m in clocks}.values())
    if not clocks:
        return pending("missing_clock", date_text=date_text)
    if len(clocks) > 2:
        return pending("multiple_times", date_text=date_text)
    if len(clocks) == 2:
        between = clock_source[clocks[0].end():clocks[1].start()].strip()
        if between not in {"-", "–", "—", "‑", "~", "～", "至", "到"}:
            return pending("multiple_times", date_text=date_text)
    clock = clocks[0]
    time_text = clock_source[clock.start():clock.end()]
    daypart, hh, mm, cn_hour, cn_minute = clock.groups()
    if selected_clock is not None:
        # The cited time span must contain the start clock, not just any word
        # from the same sentence. The daypart may be in separate date evidence.
        clock_token = time_text[len(daypart or ""):].strip()
        if clock_token not in time_part:
            return pending("missing_clock_evidence", date_text=date_text, time_text=time_part)
    hour = int(hh) if hh is not None else _number(cn_hour)
    minute = int(mm) if mm is not None else (30 if cn_minute == "半" else _number(cn_minute) if cn_minute else 0)
    if hour is None or minute is None or not 0 <= hour <= 23 or not 0 <= minute <= 59:
        return pending("invalid_clock", date_text=date_text, time_text=time_text)
    daypart = daypart or (date_text if date_text in {"今晚", "明晚", "明早", "明晨"} else "")
    if daypart in {"今晚", "明晚", "晚上", "晚"} and hour in {0, 12} and hh is None:
        return pending("ambiguous_daypart", date_text=date_text, time_text=time_text)
    if daypart in {"明早", "明晨", "早上", "早晨", "上午", "凌晨"} and hour > 12:
        return pending("conflicting_clock", date_text=date_text, time_text=time_text)
    if approximate:
        # The local source may place 约 on either side of the daypart. Do not
        # transfer a publication date or a daypart from a different event.
        parts = _DAYPART.findall(clock_prefix) + ([daypart] if daypart else [])
        morning = {"明早", "明晨", "早上", "早晨", "上午", "凌晨"}
        evening = {"今晚", "明晚", "晚上", "傍晚", "晚", "下午"}
        if ((morning.intersection(parts) and (evening.intersection(parts) or hour > 12))
                or (evening.intersection(parts) and hour in {0, 12})
                or (not parts and 1 <= hour <= 12)):
            return pending("ambiguous_daypart", date_text=date_text, time_text=time_text)
        daypart = parts[-1] if parts else ""
        if selected_clock is not None:
            if (len(_relative_matches(clock_prefix + " " + date_text, local_anchor)) > 1
                    or any(m.group() not in text for m in _DATE.finditer(_clock_notation(clock_prefix)))):
                return pending("conflicting_time_evidence", date_text=date_text, time_text=time_text)
    if hh is None and not daypart and 1 <= hour <= 12:
        if not selected_clock:
            return pending("ambiguous_daypart", date_text=date_text, time_text=time_text)
        # The model may disambiguate AM/PM, never change the cited hour/minute.
        if int(selected_clock[:2]) % 12 == hour % 12:
            hour = int(selected_clock[:2])
    if daypart in {"下午", "傍晚", "晚", "晚上", "今晚", "明晚", "中午"} and hour < 12:
        hour += 12
    if daypart in {"凌晨", "早上", "早晨", "上午", "明早", "明晨"} and hour == 12:
        hour = 0
    if selected_clock and selected_clock != f"{hour:02}:{minute:02}":
        return pending("conflicting_clock", date_text=date_text, time_text=time_text)
    resolved = day_value.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return TimeResolution(**base, date_text=date_text, time_text=time_text,
                          state="resolved", reason="resolved_from_creation_day" if creation_day else "resolved",
                          start_time=resolved.strftime("%Y-%m-%d %H:%M"), approximate=approximate)
