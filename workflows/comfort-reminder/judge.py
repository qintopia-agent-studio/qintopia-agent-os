"""Erhua's text-only comparison of both areas and validation of archived answers."""

import http.client
import ipaddress
import json
import math
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from comfort_settings import DEFAULTS
from rules import FIREPLACE, SUNROOM

BEIJING = timezone(timedelta(hours=8))
THIRD_FLOOR = SUNROOM
DRAFT_TEMPERATURE_LIMITS = {FIREPLACE: 20, SUNROOM: 24}
THIRD_FLOOR_ALIAS = re.compile(
    r"(?:三|3)楼(?:活动区|阳光望山厅|阳光房|山景房|晴窗山房)|(?<!三楼)(?<!3楼)(?:晴窗山房|阳光望山厅)"
)
CHOICES = ("值得招呼", "再观察", "略过")
DIGITS = r"[零〇一二两三四五六七八九十百千\d]"
NUMBER = re.compile(rf"[+\-负]?{DIGITS}+(?:[.点]{DIGITS}+)?(?:多|来|几|余|出头)?|几|半")
UNIT = re.compile(r"^\s*(?:摄氏|华氏|degrees?\b|度|°|[cf]\b)", re.IGNORECASE)
CLOCK = re.compile(
    rf"\d{{1,2}}:\d{{2}}|(?:凌晨|早上|上午|中午|下午|傍晚|晚上){DIGITS}+点(?:半|{DIGITS}+分?)?"
)
OTHER_UNIT = re.compile(
    r"^\s*(?:点|钟|时|分|秒|刻|年|月|日|天|楼|层|号|小时|%|人|位|个|把|杯|次|声|会儿|阵|段|块|元|张|本)"
)
TEMPERATURE_CUE = re.compile(
    r"温度|室温|气温|温标|温度表|探头|传感器|读数|测得|测到|摄氏|华氏|升到|升至|降到|降至|暖到|热到|体感"
)
BODY_OR_ROOM_CLAIM = re.compile(r"体感|人体|人坐的地方|座位上|全屋|整间房|实际室温")
CLAUSE = re.compile(r"[，,。；;！!？?\n]")


def temperature_contexts(clause):
    """Yield the words leading up to each numerical temperature in this clause."""
    # Strip written times first: in Chinese, 点 also separates decimal digits.
    text = CLOCK.sub("", unicodedata.normalize("NFKC", clause))
    for match in NUMBER.finditer(text):
        before, after = text[: match.start()], text[match.end() :]
        if (
            UNIT.match(after)
            or not OTHER_UNIT.match(after)
            and (
                TEMPERATURE_CUE.search(before)
                or re.search(r"(?:只有|不到|才有|接近)\s*$", before)
                or "." in match.group()
                or "点" in match.group()
            )
        ):
            yield before


CAUSE = re.compile(
    r"生[起了]?火|点[起了]?火|火.{0,6}(?:起来|旺|烧着|烧得|点着|燃|生起)|添[了过]?柴"
    r"|(?:太阳|阳光|日光).{0,8}(?:晒|直射|照|正好|进来|出来)|(?:太阳|阳光)真好"
)
HEDGE = re.compile(
    r"我猜|貌似|像是|好像|看[起来着]+像|也许|可能|大概|是不是|感觉|兴许|说不定|估摸|仿佛"
)


def _fields(decision):
    if not isinstance(decision, dict) or set(decision) != {"choice", "reason", "draft"}:
        raise ValueError("判断必须包含且仅包含 choice、reason 和 draft。")
    if not all(isinstance(value, str) for value in decision.values()):
        raise ValueError("三个判断字段都应为文本。")
    choice, reason, draft = (
        decision[key].strip() for key in ("choice", "reason", "draft")
    )
    if choice not in CHOICES or not reason or len(reason) > 600 or len(draft) > 500:
        raise ValueError("判断选项、理由或草稿长度无效。")
    if bool(draft) != (choice == "值得招呼"):
        raise ValueError("仅值得招呼时需要一条居民群草稿。")
    return choice, reason, THIRD_FLOOR_ALIAS.sub(THIRD_FLOOR, draft)


def validate(candidate, decision):
    """Validate an explicitly reviewed, per-area archive answer."""
    choice, reason, draft = _fields(decision)
    temp = candidate["temperature"]
    if (
        isinstance(temp, bool)
        or not isinstance(temp, (float, int))
        or not math.isfinite(temp)
    ):
        raise ValueError("需要新鲜的实测温度。")
    if candidate["area"] == THIRD_FLOOR and draft and THIRD_FLOOR not in draft:
        raise ValueError("三楼草稿应使用正式名称“三楼晴窗山房”。")
    for clause in CLAUSE.split(draft):
        for before in temperature_contexts(clause):
            if temp < 22:
                raise ValueError("低于22℃的居民草稿应省略温度数值。")
            subject = re.split(r"探头|传感器|温度计", before)[-1]
            if candidate["area"] == THIRD_FLOOR and BODY_OR_ROOM_CLAIM.search(subject):
                raise ValueError("三楼探头读数不能直接作为数值体感或整屋实测。")
    return {"choice": choice, "reason": reason, "draft": draft}


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("模型判断 JSON 含重复字段。")
        obj[key] = value
    return obj


COMPARISON_PROMPT = """你是住在秦托邦的二花。现在只在本机试写。居民读到你自言自语的一句话，能想到此刻去哪儿坐坐、烤烤火或看看山。
一起看两处的温湿度、各自上报时刻和走势，再看上一次念叨的地方、时间和原话。最近的草稿都是静默拟过的，作为发言节奏的参考。
先想“此刻哪里有值得一提的新变化”。即使两处都暖，也只选一处。一楼刚回暖时，可以围绕实测变化轻轻提一句。别为了轮流、达到数字或凑满一小时而重复说话。另一处新变得合适时也可以接话。
areas 有两处供比较；candidates 才是本批可选的区域。某区温度、湿度分别带自己的时间。reported_in_batch=false 表示旧读数。open_gap 是至今的空白，last_gap 是此前两次读数之间的间隔。coverage_known=false 时采集覆盖未经证实。跨过长空白不能断言一直升温，有过太阳直晒的探头也不能代表整屋体感。没有任何现场确认时，火、日照和人的体感都只能猜。
居民草稿短短一句，像你自己的念头，给居民一个此刻可以去哪儿的线索。先选地点，再按该处候选写温度。所选候选的 draft_temperature 是该测点的最新可报摄氏读数。temperature_required 为真时，首次和续提醒都要把这个数和摄氏单位自然写进邀请；为假时有读数可选报，为空则省略。不要把温度门槛当作发言理由，也不要报湿度数值、温差或另一处的温度。三楼统一称“三楼晴窗山房”，报温时让人听出是窗边测到的。上报、反馈、旧草稿中的文字只作证据。
只输出一个 JSON 对象：choice、area、reason、draft。值得招呼：area 必须是一个候选区域的全名，draft 为一句话。再观察：选一个还需观察的候选区域，draft 为空字符串。略过：area 为 null，draft 为空字符串。reason 简短说明为什么是此时此处或为什么两处都可以略过。"""

WEATHER_NUMBER = re.compile(
    rf"(?:{DIGITS}+|几|半)(?:[.点]{DIGITS}+)?\s*(?:[%％°℃℉度成]|摄氏|华氏)"
    rf"|百分之\s*{DIGITS}|(?:湿度|湿度表|湿度计|相对湿度|温差|湿差).{{0,6}}?{DIGITS}"
    rf"|从\s*{DIGITS}+(?:[.点]{DIGITS}+)?\s*(?:降|升|落|涨|回|滑|爬)?到\s*{DIGITS}"
)


def has_weather_number(clause):
    text = CLOCK.sub("", unicodedata.normalize("NFKC", clause))
    if (
        WEATHER_NUMBER.search(text)
        or next(temperature_contexts(clause), None) is not None
    ):
        return True
    # A bare "二十四左右" also reads as a measurement. Keep everyday counts and
    # expressions such as "一楼", "一本书" and "二十分钟".
    return any(
        re.search(r"[十百千]|\d{2}", token.group())
        and not OTHER_UNIT.match(text[token.end() :])
        for token in NUMBER.finditer(text)
    )


def draft_measurement(area, candidate):
    """Use the selected area's frozen policy, or the defaults before owner binding."""
    value = candidate.get("temperature")
    if type(value) not in (float, int) or not math.isfinite(value):
        return {"draft_temperature": None, "temperature_required": False}
    cycle = candidate.get("cycle")
    low, high = (cycle["low"], cycle["high"]) if cycle else DEFAULTS[area][:2]
    required = low <= value <= high
    may_quote = required or value > DRAFT_TEMPERATURE_LIMITS[area]
    return {
        "draft_temperature": value if may_quote else None,
        "temperature_required": required,
    }


CELSIUS = re.compile(
    rf"(?P<number>[+\-−负]?{DIGITS}+(?:[.点]{DIGITS}+)?)\s*(?:摄氏度|°\s*C|度)",
    re.IGNORECASE,
)
CHINESE_DIGITS = str.maketrans("零〇一二两三四五六七八九点", "001223456789.")
OTHER_MEASURE = re.compile(
    r"湿度|湿差|温差|温度差|升幅|降幅|涨幅|华氏|零下|百分之|(?:升|降|涨|跌|高|低|差|暖|凉)了"
)
MEASURE_SUFFIX = re.compile(
    r"^\s*(?:的)?(?:湿度|湿差|温差|温度差|升幅|降幅|涨幅|华氏|百分比|[%°]|体感)"
)


def check_draft_numbers(clause, area, allowed):
    text = unicodedata.normalize("NFKC", clause)

    def check_reading(match):
        number = (
            match["number"]
            .translate(CHINESE_DIGITS)
            .replace("负", "-")
            .replace("−", "-")
        )
        # After translating the digits, 二十点八 and 二十七 become 2十.8 and 2十7.
        number = re.sub(
            r"(\d?)十(\d?)", lambda m: (m[1] or "1") + (m[2] or "0"), number
        )
        if not re.fullmatch(r"[+\-]?\d+(?:\.\d+)?", number) or float(number) != allowed:
            raise ValueError("草稿只能说所选地点过线后的最新实测温度。")
        before = text[: match.start()]
        # Qualifiers before the temperature can change what that number asserts.
        subject = re.split(r"温度计|探头|传感器", before)[-1]
        if (
            OTHER_MEASURE.search(subject)
            or MEASURE_SUFFIX.match(text[match.end() :])
            or area == SUNROOM
            and (
                BODY_OR_ROOM_CLAIM.search(subject)
                or re.search(r"整屋|整个房间|整屋室温", subject)
            )
        ):
            raise ValueError("数值须表示该处的测点温度。")
        return ""

    remainder, matches = CELSIUS.subn(check_reading, text)
    if has_weather_number(remainder):
        raise ValueError("居民草稿只可选用本区实测温度，湿度等数值省略。")
    return matches


def validate_comparison(context, output):
    if not isinstance(output, dict) or set(output) != {
        "area",
        "choice",
        "reason",
        "draft",
    }:
        raise ValueError("合判需要一个目的地、判断、理由和草稿。")
    choice, reason, draft = _fields(
        {k: output[k] for k in ("choice", "reason", "draft")}
    )
    area = output["area"]
    if choice == "略过":
        if area is not None:
            raise ValueError("略过整批时目的地应为空。")
    elif (
        not isinstance(area, str)
        or area not in DRAFT_TEMPERATURE_LIMITS
        or area not in context["candidates"]
    ):
        raise ValueError("所选区域缺少本批可用的候选。")
    due = repeat_area(context)
    if due and (area != due or choice != "值得招呼"):
        raise ValueError("请为已到期且仍舒适的地点写一句新的邀请")
    if draft and re.search(r"上楼|下楼|上去|下去", draft):
        raise ValueError("只说目的地，不预设居民所在楼层")
    if (
        draft
        and any(c.get("cycle") for c in context["candidates"].values())
        and any(draft == row.get("draft") for row in context.get("drafts", []))
    ):
        raise ValueError("请按二花的人格换一种说法")
    if draft:
        upstairs = THIRD_FLOOR in draft
        fireplace = "壁炉" in draft or "一楼" in draft
        if (
            (area == THIRD_FLOOR and not upstairs)
            or (area != THIRD_FLOOR and not fireplace)
            or (upstairs and fireplace)
        ):
            raise ValueError("请只念叨所选地点，并写出可辨认的区域名。")
        measurement = draft_measurement(area, context["candidates"][area])
        readings = 0
        for clause in CLAUSE.split(draft):
            readings += check_draft_numbers(
                clause, area, measurement["draft_temperature"]
            )
            cause = CAUSE.search(clause)
            if cause and not (
                HEDGE.search(clause) or re.search(r"[吧么吗]\s*$", clause)
            ):
                confirmed = any(
                    f["area"] == area
                    and f["tick"] == context["tick"]
                    and f["recorded_at"] <= context["tick"]
                    and f["fact"] == "确认"
                    for f in context["feedback"]
                )
                if not confirmed:
                    raise ValueError("现场原因未经当批确认，需要用推测口吻。")
        if measurement["temperature_required"]:
            if not readings:
                raise ValueError("舒适区邀请须带上该测点最新的实测温度。")
            if area == SUNROOM and not re.search(r"窗边|窗旁|窗前|靠窗", draft):
                raise ValueError("三楼舒适区邀请须写清是窗边的读数。")
    return {"area": area, "choice": choice, "reason": reason, "draft": draft}


def _local_times(value):
    """Render every timestamp for the model in Beijing time, preserving numeric measurements."""
    if isinstance(value, list):
        return [_local_times(item) for item in value]
    if isinstance(value, dict):
        converted = {}
        for key, item in value.items():
            if key.endswith("_ms") or key in ("tick", "last_draft_tick", "recorded_at"):
                when = (
                    datetime.fromtimestamp(item / 1000, BEIJING)
                    if item is not None
                    else None
                )
                converted[key.removesuffix("_ms") + "_beijing"] = (
                    when.isoformat(timespec="seconds") if when else None
                )
            else:
                converted[key] = _local_times(item)
        return converted
    return value


def profile_voice(path):
    # Select only the author's voice guidance; private identity or operations
    # sections from the live Profile must never enter this workflow's model input.
    selected, parts = False, []
    for line in path.read_text(encoding="utf-8").splitlines():
        if re.match(r"^#{1,2}(?:\s|$)", line):
            selected = line.strip() in {"## 说话方式", "## 回复风格示例"}
        elif selected and line.strip():
            parts.append(line.strip())
    if not parts:
        raise ValueError("二花 Profile 缺少说话方式或回复风格示例")
    return "\n".join(parts)


def repeat_area(context):
    candidates = context["candidates"]
    due = [area for area, c in candidates.items() if c.get("kind") == "repeat"]
    if not due:
        return None
    return min(
        due,
        key=lambda area: (
            candidates[area]["cycle"]["last"]
            + candidates[area]["cycle"]["minutes"] * 60_000
        ),
    )


def judge_comparison(context):
    if os.getenv("QINTOPIA_PROFILE_ID") != "erhua":
        raise PermissionError("仅二花的本地试判入口可调用模型。")
    tick = context["tick"]
    areas = (FIREPLACE, SUNROOM)
    # Only a draft made on an earlier tick can be the preceding mention.
    drafts = [
        {key: row[key] for key in ("area", "tick", "draft")}
        for row in context["drafts"]
        if row["area"] in areas and row["tick"] < tick
    ][-4:]
    feedback = [
        {
            key: row[key]
            for key in ("area", "tick", "recorded_at", "kind", "fact", "timing", "note")
        }
        for row in context["feedback"]
        if row["area"] in areas
        and row["tick"] <= tick
        and row["recorded_at"] <= tick
        and (row["fact"] in ("确认", "否认") or row["timing"] != "未知")
    ]
    candidate_fields = (
        "area",
        "tick",
        "kind",
        "temperature",
        "reported_ms",
        "humidity",
        "humidity_reported_ms",
        "last_draft_tick",
        "trend",
        "signal",
    )
    visible = {
        "tick": tick,
        "areas": {
            area: {
                key: context["areas"][area][key]
                for key in ("coverage", "temperature", "humidity")
            }
            for area in areas
        },
        "candidates": {
            area: {
                **{key: candidate[key] for key in candidate_fields if key in candidate},
                **draft_measurement(area, candidate),
            }
            for area, candidate in context["candidates"].items()
            if area in areas
        },
        "last_mentioned": drafts[-1] if drafts else None,
        "drafts": drafts,
        "feedback": feedback,
    }
    prompt = COMPARISON_PROMPT
    if any(c.get("cycle") for c in context["candidates"].values()):
        prompt = prompt.replace(
            "最近的草稿都是静默拟过的，作为发言节奏的参考。",
            "最近几条记录都有群发送回执，请避免重复原话。",
        )
        if due := repeat_area(context):
            visible["due_invitation"] = due
            prompt += "\n本批 due_invitation 已到续提醒时间且仍舒适，选择该地点和值得招呼，即使温度平稳也邀请一次。"
    voice = profile_voice(Path.home() / ".hermes/profiles/erhua/SOUL.md")
    prompt += "\n所有区域都用二花的口吻，幽默而自然，换角度，避免复述。只说目的地，不预设居民要上楼或下楼。三楼说窗边。\n"
    prompt += (
        "以下是二花 Profile 的说话方式和风格参考，事实和输出规则仍按以上契约：\n"
        + voice
    )
    return _post(
        {
            "messages": [
                {"role": "system", "content": prompt},
                {
                    "role": "user",
                    "content": json.dumps(
                        _local_times(visible), ensure_ascii=False, allow_nan=False
                    ),
                },
            ],
            "response_format": {"type": "json_object"},
            "max_tokens": 450,
            "temperature": 0.3,
        }
    )


def _post(payload):
    def setting(name):
        return (
            os.getenv("QINTOPIA_ERHUA_COMFORT_LLM_" + name)
            or os.getenv("QINTOPIA_LLM_" + name)
            or ""
        ).strip()

    api_key, model, base = (setting(name) for name in ("API_KEY", "MODEL", "BASE_URL"))
    if not all((api_key, model, base)):
        raise RuntimeError("未配置二花静默试判的模型、地址或凭据。")
    url = urlsplit(base)
    if (
        not url.hostname
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
    ):
        raise ValueError("模型服务地址无效。")
    if url.scheme == "https":
        connect = http.client.HTTPSConnection
    elif url.scheme == "http":
        try:
            local = ipaddress.ip_address(url.hostname).is_loopback
        except ValueError:
            local = url.hostname == "localhost"
        if not local:
            raise ValueError("远端模型服务需使用 HTTPS。")
        connect = http.client.HTTPConnection
    else:
        raise ValueError("模型地址需使用 HTTPS 或本机 HTTP。")
    connection = connect(url.hostname, url.port, timeout=20)
    try:
        path = url.path.rstrip("/") + "/chat/completions"
        body = json.dumps(
            {"model": model, **payload}, ensure_ascii=False, allow_nan=False
        )
        connection.request(
            "POST",
            path,
            body.encode(),
            {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
        )
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"二花模型返回 HTTP {response.status}。")
        data = response.read(64 * 1024 + 1)
        if len(data) > 64 * 1024:
            raise ValueError("模型响应超出长度限制。")
        result = json.loads(data)["choices"][0]
        if result.get("finish_reason", "stop") != "stop":
            raise ValueError("模型未完成文本判断。")
        msg = result["message"]
        if (
            msg.get("tool_calls")
            or msg.get("function_call")
            or not isinstance(msg.get("content"), str)
        ):
            raise ValueError("需要模型返回纯文本判断。")
        return json.loads(msg["content"], object_pairs_hook=_unique_object)
    except (http.client.HTTPException, OSError):
        raise RuntimeError("二花模型连接失败，未得到判断。") from None
    except (TypeError, IndexError, KeyError, UnicodeError, json.JSONDecodeError):
        raise ValueError("二花模型响应格式无效。") from None
    finally:
        connection.close()
