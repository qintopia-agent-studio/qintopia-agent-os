import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

QIWE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(QIWE))
from solitaire.feishu_writer import FeishuActivityMapping, FeishuActivityWriter


class DiaryWriterTest(unittest.TestCase):
    DATE_COLUMNS = {'活动计划时间', '接龙发起时间', '最后更新时间', '活动前提醒时间'}

    def setUp(self):
        mapping = FeishuActivityMapping.load(str(QIWE / 'docs/examples/activity-diary-occurrence.mapping.json'))
        mapping.enabled = True
        mapping.mode = 'live'
        self.writer = FeishuActivityWriter(mapping)
        self.fields = {'activity_id': 'act_test', 'source_group_id': 'group_test', 'status': 'active'}
        self.row = {}
        self.calls = []
        self.enter_patch(patch.dict(os.environ, {
            mapping.app_token_env: 'test_app', mapping.table_id_env: 'test_table',
            'QINTOPIA_FEISHU_ACTIVITY_TENANT_ACCESS_TOKEN': 'test_token',
            'QINTOPIA_FEISHU_ACTIVITY_WRITE_ENABLE': 'true',
            'QINTOPIA_FEISHU_ACTIVITY_ALLOWED_GROUPS': 'group_test',
        }, clear=True))
        self.enter_patch(patch.object(self.writer, '_request', side_effect=self.request))

    def enter_patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def request(self, path, token, payload, *, method):
        if path.endswith('/search'):
            self.calls.append('search')
            items = [{'record_id': 'rec_test'}] if self.row else []
            return {'code': 0, 'data': {'items': items}}
        self.calls.append(method)
        self.assertEqual(path.rsplit('/', 1)[-1], 'records' if method == 'POST' else 'rec_test')
        fields = payload['fields']
        for name in self.DATE_COLUMNS.intersection(fields):
            if type(fields[name]) is not int:
                return {'code': 1254064, 'msg': 'DatetimeFieldConvFail'}
        self.row.update(fields)
        return {'code': 0, 'data': {'record': {'record_id': 'rec_test'}}}

    def test_create_with_diary_columns(self):
        raw = '模拟集合：西门\n1. 模拟成员\n'
        result = self.writer.write(dict(self.fields, raw_solitaire_text=raw, activity_location='西门',
                                        start_time='2026-06-12 21:30', activity_reminder_at='2026-06-12 21:20',
                                        activity_reminder_status='待提醒'))
        self.assertTrue(result.success, result.error)
        self.assertEqual(self.calls, ['search', 'POST'])
        self.assertEqual(self.row, {'活动ID': 'act_test', '群ID': 'group_test', '群接龙原文': raw, '活动地点': '西门',
                                    '活动计划时间': 1781271000000, '活动前提醒时间': 1781270400000,
                                    '活动前提醒状态': '待提醒', '活动状态': '待执行', '补录状态': '未补录'})

    def test_updates_do_not_reset_manual_state_or_erase_unknown_fields(self):
        for record_id in ('', 'rec_test'):
            with self.subTest(record_id=record_id):
                self.calls.clear()
                self.row = {'活动状态': '已完成', '补录状态': '已补录', '活动地点': '西门', '群接龙原文': '旧接龙',
                            '活动前提醒状态': '已提醒', '活动计划时间': 1781271000000, '活动前提醒时间': 1781270400000}
                old = self.row.copy()
                result = self.writer.write(dict(self.fields, participant_count=3, activity_location='  ',
                                                raw_solitaire_text=None, start_time='', activity_reminder_at=None,
                                                activity_reminder_status=''), record_id=record_id)
                self.assertTrue(result.success, result.error)
                self.assertEqual(self.calls, ['PUT'] if record_id else ['search', 'PUT'])
                update = {'活动ID': 'act_test', '群ID': 'group_test', '参与人数': 3}
                self.assertEqual(result.mapped_fields, update)
                self.assertEqual(self.row, {**old, **update})

    def test_invalid_dates_are_omitted_even_without_legacy_type_metadata(self):
        for legacy in (False, True):
            if legacy:
                self.writer.mapping.field_types.clear()
            for value in ('', None, '23:00', '2026-02-31', False, float('nan'), float('inf'), 1.5):
                with self.subTest(legacy=legacy, value=value):
                    self.row.clear()
                    result = self.writer.write(dict(self.fields, start_time=value, last_seen_at=value,
                                                    solitaire_created_at=value, activity_reminder_at=value))
                    self.assertTrue(result.success, result.error)
                    self.assertTrue(self.DATE_COLUMNS.isdisjoint(self.row))
                    self.assertEqual(self.row['活动ID'], 'act_test')

    def test_old_defaults_cannot_supply_missing_source_fields(self):
        self.writer.mapping.fields.pop('activity_reminder_at')
        self.writer.mapping.default_fields.update({
            '活动前提醒时间': '', '活动计划时间': '待确认', '活动前提醒状态': '已提醒',
            '活动地点': '待确认', '群接龙原文': None,
        })
        result = self.writer.write(self.fields)
        self.assertTrue(result.success, result.error)
        self.assertEqual(self.row, {'活动ID': 'act_test', '群ID': 'group_test', '活动状态': '待执行', '补录状态': '未补录'})

    def test_allowlist_and_dry_run_still_short_circuit_requests(self):
        self.assertFalse(self.writer.write(dict(self.fields, source_group_id='other_group')).success)
        self.writer.mapping.mode = 'dry_run'
        result = self.writer.write(self.fields)
        self.assertTrue(result.success)
        self.assertEqual(result.mapped_fields['补录状态'], '未补录')
        self.assertFalse(self.calls)
