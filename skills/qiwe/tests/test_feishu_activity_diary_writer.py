import json
import os
import sys
import unittest
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import MagicMock, patch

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

    def request(self, path, token, payload, *, method, body=True):
        if method == 'GET':
            self.assertEqual(path, '/bitable/v1/apps/test_app/tables/test_table/fields?page_size=200')
            self.assertFalse(body)
            self.calls.append('fields')
            return {'code': 0, 'data': {'items': [
                {'field_name': '活动地点', 'type': 3, 'property': {'options': [
                    {'name': '其他'}, {'name': '二楼会议室'}, {'name': '爻光漆愈'},
                ]}},
                {'field_name': '活动类型', 'type': 3, 'property': {'options': [{'name': 'Family Day'}]}},
            ]}}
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
                                         activity_subject='【Family】 Day', activity_type='社区活动',
                                        start_time='2026-06-12 21:30', activity_reminder_at='2026-06-12 21:20',
                                        activity_reminder_status='待提醒'))
        self.assertTrue(result.success, result.error)
        self.assertEqual(self.calls, ['search', 'fields', 'POST'])
        self.assertEqual(self.row, {'活动ID': 'act_test', '群ID': 'group_test', '群接龙原文': raw, '活动地点': '其他',
                                     '活动内容': '【Family】 Day', '活动类型': 'Family Day',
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

    def test_dry_run_normalizes_only_explicit_diary_selects(self):
        self.writer.mapping.mode = 'dry_run'
        for source, expected in (
            ('秦托邦 2 楼会议室', '二楼会议室'), ('社区三层', '社区三楼'),
            ('秦托邦社区', '秦托邦社区（未注明具体位置）'), ('小草坪', '小草坪'),
            ('社区外草坪', '社区草坪'), ('爻光漆愈（三楼）', '爻光漆愈'), ('北门', '其他'),
            ('社区二楼或三楼', None), ('目前待定', None), ('', None), (['陶陶居'], None),
        ):
            with self.subTest(source=source):
                result = self.writer.write(dict(self.fields, activity_location=source, activity_type='学习分享'))
                self.assertEqual(result.mapped_fields.get('活动地点'), expected)
                self.assertEqual(result.mapped_fields['活动类型'], '知识分享类')
        self.assertFalse(self.calls)
        self.writer.mapping.field_types.clear()
        old = self.writer.write(dict(self.fields, activity_location='北门', activity_type='学习分享'))
        self.assertEqual((old.mapped_fields['活动地点'], old.mapped_fields['活动类型']), ('北门', '学习分享'))

    def test_live_omits_options_no_longer_on_target_and_respects_defaults(self):
        self.row = {'活动地点': '二楼会议室', '活动类型': 'Family Day'}
        self.writer.mapping.default_fields['活动类型'] = '未经核对的默认选项'
        with self.assertLogs('solitaire.feishu_writer', level='WARNING'):
            result = self.writer.write(dict(self.fields, activity_location='陶陶居', activity_type='不支持'), record_id='rec_test')
        self.assertTrue(result.success, result.error)
        self.assertEqual(self.calls, ['fields', 'PUT'])
        self.assertNotIn('活动地点', result.mapped_fields)
        self.assertNotIn('活动类型', result.mapped_fields)
        self.assertEqual((self.row['活动地点'], self.row['活动类型']), ('二楼会议室', 'Family Day'))
        self.writer.mapping.mode = 'dry_run'
        self.assertNotIn('活动类型', self.writer.write(self.fields).mapped_fields)

    def test_unavailable_or_wrong_schema_never_receives_selects(self):
        for response in (
            RuntimeError('simulated field read error'),
            {'code': 0, 'data': {'items': None}},
            {'code': 0, 'data': {'items': [
                {'field_name': '活动类型', 'type': 4, 'property': {'options': [{'name': 'Family Day'}]}},
            ]}},
        ):
            with self.subTest(response=response), patch.object(self.writer, '_request', side_effect=[
                {'code': 0, 'data': {'items': []}}, response, {'code': 0, 'data': {'record_id': 'rec_test'}},
            ]) as request, self.assertLogs('solitaire.feishu_writer', level='WARNING'):
                result = self.writer.write(dict(self.fields, activity_location='二楼会议室', activity_type='Family Day'))
                self.assertTrue(result.success, result.error)
                submitted = request.call_args.args[2]['fields']
                self.assertEqual(submitted['活动ID'], 'act_test')
                self.assertTrue({'活动类型', '活动地点'}.isdisjoint(submitted))

    def test_field_response_read_failure_still_updates_existing_row(self):
        writer = FeishuActivityWriter(self.writer.mapping)
        for failure in (TimeoutError('simulated timeout'), IncompleteRead(b''), b'\xff'):
            with self.subTest(failure=failure):
                fields_response = MagicMock()
                read = fields_response.__enter__.return_value.read
                if isinstance(failure, bytes):
                    read.return_value = failure
                else:
                    read.side_effect = failure
                record_response = MagicMock()
                record_response.__enter__.return_value.read.return_value = b'{"code":0}'
                with patch('solitaire.feishu_writer.urllib.request.urlopen', side_effect=[fields_response, record_response]) as urlopen, \
                        self.assertLogs('solitaire.feishu_writer', level='WARNING'):
                    result = writer.write(dict(self.fields, activity_location='二楼会议室',
                                               activity_type='Family Day', activity_subject='明天家庭日',
                                            participant_count=3), record_id='rec_test')
                self.assertTrue(result.success, result.error)
                self.assertEqual(result.record_id, 'rec_test')
                field_get, record_put = [call.args[0] for call in urlopen.call_args_list]
                self.assertEqual(field_get.get_method(), 'GET')
                self.assertEqual(record_put.get_method(), 'PUT')
                self.assertTrue(record_put.full_url.endswith('/records/rec_test'))
                self.assertEqual(json.loads(record_put.data)['fields'], {
                    '活动ID': 'act_test', '群ID': 'group_test', '活动内容': '明天家庭日', '参与人数': 3,
                })

    def test_signup_keeps_known_venue_when_new_source_is_unresolved(self):
        self.row = {'活动地点': '爻光漆愈'}
        for text in ('秦托邦社区二楼的会议室', '秦托邦社区的二楼会议室'):
            with self.subTest(text=text):
                result = self.writer.write(dict(self.fields, activity_location=text), record_id='rec_test')
                self.assertTrue(result.success, result.error)
                self.assertEqual(self.row['活动地点'], '二楼会议室')
        self.row['活动地点'] = '二楼会议室'
        for text in ('另行通知', '稍后公布', '集合地点另行通知', '集合地点稍后通知'):
            with self.subTest(text=text):
                result = self.writer.write(dict(self.fields, activity_location=text, participant_count=3), record_id='rec_test')
                self.assertTrue(result.success, result.error)
                self.assertNotIn('活动地点', result.mapped_fields)
                self.assertEqual(self.row['活动地点'], '二楼会议室')
                self.assertEqual(self.row['参与人数'], 3)

    def test_family_day_override_requires_explicit_overall_title(self):
        self.writer.mapping.mode = 'dry_run'
        for subject, expected in (
            ('【Family Day】社区亲子聚会', 'Family Day'),
            ('【家庭日】社区亲子聚会', 'Family Day'),
            ('「社区家庭日」亲子聚会', 'Family Day'),
            ('明天家庭日', 'Family Day'),
            ('【Family】 Day', 'Family Day'),
            ('社区聚会，下午参加 Family Day', '社区活动'),
            ('Family Daycare', '社区活动'),
            ('【Family Daycare】亲子活动', '社区活动'),
        ):
            with self.subTest(subject=subject):
                result = self.writer.write(dict(self.fields, activity_subject=subject, activity_type='社区活动'))
                self.assertTrue(result.success, result.error)
                self.assertEqual(result.mapped_fields['活动类型'], expected)

    def test_signup_does_not_write_family_day_based_only_on_model_category(self):
        self.row = {'活动类型': '社区活动'}
        for activity_type in ('Family Day', '家庭日', '社区家庭日', '【Family】Day'):
            with self.subTest(activity_type=activity_type):
                result = self.writer.write(dict(
                    self.fields, activity_subject='社区聚会，下午参加 Family Day',
                    activity_type=activity_type, participant_count=3,
                ), record_id='rec_test')
                self.assertTrue(result.success, result.error)
                self.assertNotIn('活动类型', result.mapped_fields)
                self.assertEqual(self.row['活动类型'], '社区活动')
                self.assertEqual(self.row['参与人数'], 3)
