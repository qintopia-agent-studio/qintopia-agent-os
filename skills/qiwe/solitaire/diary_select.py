"""Versioned business choices for the Erhua activity occurrence diary."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

ACTIVITY_TYPE_OPTIONS = (
    "知识分享类", "疗愈冥想类", "户外运动🏃‍♀️", "自然探索", "传统节日类", "桌游棋牌类",
    "书音影分享", "手工创意类", "美食研究", "自我探索", "运动娱乐", "其他", "餐饮聚会",
    "社区活动", "志愿服务", "旅行出游", "创业与工作实践", "Family Day",
)

_COMMUNITY = "秦托邦社区（未注明具体位置）"
_OTHER = "其他"
_LOCATION_ALIASES = {
    "社区一楼": ("一楼",),
    "一楼大厅": ("一楼大堂", "大厅", "大堂"),
    "一楼吧台": ("吧台",),
    "一楼公共客厅": ("公共客厅", "一楼客厅"),
    "一楼游戏间": ("游戏间",),
    "一楼健身房": ("健身房",),
    "一楼餐厅": ("一楼食堂",),
    "社区二楼": ("二楼",),
    "二楼会议室": ("社区会议室", "二楼的会议室"),
    "社区三楼": ("三楼", "三楼活动室"),
    "社区门口": ("秦托邦门口",),
    "社区草坪": ("草坪", "社区门口草坪", "社区外草坪"),
    "大草坪": (),
    "小草坪": (),
    _COMMUNITY: ("秦托邦", "社区", "秦托邦社区"),
    "陶陶居": (),
    "爻光漆愈": ("爻光漆愈(三楼)", "止观空间"),
}
LOCATION_OPTIONS = (*_LOCATION_ALIASES, _OTHER)

_TYPE_ALIASES = {
    "手作体验": "手工创意类",
    "学习分享": "知识分享类",
    "户外运动": "户外运动🏃‍♀️",
}
_UNRESOLVED_LOCATION = re.compile(
    r"待定|待确认|再定|未定|未确定|暂定|待通知|(?:另行|稍后)(?:通知|公布)|不详|未注明|可能|备选|或|/|[、;；]"
)
_LOCATION_PLACEHOLDERS = {"其他", "未知", "无", "不明", "线下", "现场", "集合点", "活动地点", "原地"}
_FAMILY_DAY_LABEL = r"(?:family\s*day|(?:社区)?家庭日)"
_FAMILY_DAY = re.compile(
    r"^(?:(?:今天|明天|后天)\s*)?(?:"
    rf"【{_FAMILY_DAY_LABEL}】|\[{_FAMILY_DAY_LABEL}\]|「{_FAMILY_DAY_LABEL}」|"
    rf"(?:{_FAMILY_DAY_LABEL}|【family】\s*day|\[family\]\s*day|「family」\s*day)"
    r"(?=$|[\s:：！!（(,，、]))",
    re.IGNORECASE,
)


def _location_key(value: str) -> str:
    key = re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))
    return re.sub(r"([123一二三])[楼层]", lambda match: {"1": "一", "2": "二", "3": "三"}.get(match[1], match[1]) + "楼", key)


_LOCATION_KEYS = {
    _location_key(spelling): option
    for option, aliases in _LOCATION_ALIASES.items()
    for spelling in (option, *aliases)
}


def diary_location(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.splitlines()) != 1:
        return ""
    key = _location_key(value)
    # This option describes a storage label, not a literal venue from the source.
    if key != _location_key(_COMMUNITY) and (_UNRESOLVED_LOCATION.search(key) or key in _LOCATION_PLACEHOLDERS):
        return ""
    if key in _LOCATION_KEYS:
        return _LOCATION_KEYS[key]
    short = re.sub(r"^(?:秦托邦(?:社区)?|社区)的?", "", key)
    if short in _LOCATION_KEYS:
        return _LOCATION_KEYS[short]
    return _OTHER


def diary_activity_type(value: Any, subject: Any) -> str:
    if isinstance(subject, str) and _FAMILY_DAY.match(subject.strip()):
        return "Family Day"
    if not isinstance(value, str):
        return ""
    label = value.strip()
    if label == "Family Day":
        return ""
    return label if label in ACTIVITY_TYPE_OPTIONS else _TYPE_ALIASES.get(re.sub(r"\s+", "", label.casefold()), "")
