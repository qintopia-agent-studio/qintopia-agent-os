"""活动地点与接龙原文：模拟平台入站及模型返回；无网络。"""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from adapter import parse_qiwe_payload
from qiwe_events import normalized_event_from_parsed
from solitaire.llm_parser import HermesSolitaireContentParser
from solitaire.parser import parse_activity_record


def inbound(data, msg_type=213):
    payload = {"eventCode": "group_msg_event", "data": json.dumps({
        "cmd": 15000, "fromRoomId": 100, "senderId": 1, "msgType": msg_type,
        "msgUniqueIdentifier": "simulated-signup", "msgData": data,
    })}
    return normalized_event_from_parsed(parse_qiwe_payload(payload))


class DiaryParserTests(unittest.IsolatedAsyncioTestCase):
    async def activity(self, event, **fields):
        result = {"is_activity": True, "activity_subject": "模拟家庭日", "activity_type": "社区活动",
                  "activity_detail": "模型的摘要", "start_time": "", "participant_names": ["模拟甲"],
                  "promo_text": "欢迎参加", **fields}
        llm = SimpleNamespace(acomplete=AsyncMock(return_value=SimpleNamespace(text=json.dumps(result))))
        return await parse_activity_record(event, HermesSolitaireContentParser(llm))

    async def test_structured_title_is_complete_and_not_generated(self):
        raw = "  #Group Note\r\n1. 上午在北门  A座集合\r\n2. 下午到南馆游戏\r\n\r\n"
        raw += "\r\n".join(f"{i}. 模拟报名人员{i}" for i in range(1, 201)) + "  \r\n"
        event = inbound({"title": raw, "solitaireInfo": {"items": [{"range": "1-2", "userId": 1}]}})
        fields = (await self.activity(event, activity_location="北门  A座", raw_solitaire_text="改写")).to_internal_fields()
        self.assertEqual(fields["raw_solitaire_text"], raw)
        self.assertGreater(len(raw), 1200)
        self.assertNotIn("200. 模拟报名人员200", fields["raw_summary"])
        self.assertEqual(fields["activity_location"], "北门  A座")

    async def test_plain_content_in_solitaire_protocol_preserves_original(self):
        raw = "#接龙\n北门集合\n\n1. 模拟甲\n"
        record = await self.activity(inbound({"content": raw}), activity_location="北门")
        self.assertEqual(record.raw_solitaire_text, raw)
        self.assertEqual(record.activity_location, "北门")
        self.assertEqual(inbound({"content": raw}, msg_type=2).message_kind, "text")

    async def test_invalid_location_does_not_discard_activity(self):
        for candidate in ("南展厅", "北展厅", "东馆", "", None):
            with self.subTest(candidate=candidate):
                raw = "#接龙\n周末分享会，地点待定。\n\n1、模拟甲\n备注：南展厅\n2、北展厅"
                event = SimpleNamespace(message_kind="solitaire", text=raw)
                record = await self.activity(event, activity_location=candidate)
                self.assertEqual(record.activity_location, "")
                self.assertEqual(record.raw_solitaire_text, raw)

    async def test_legacy_missing_location_and_attachment_title(self):
        raw = "#接龙\r\n模拟活动\r\n1. 模拟甲\r\n"
        record = await self.activity(SimpleNamespace(message_kind="solitaire", attachments=[{"title": raw}]))
        self.assertEqual(record.raw_solitaire_text, raw)
        self.assertEqual(record.activity_location, "")
