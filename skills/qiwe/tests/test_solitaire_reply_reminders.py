"""Simulated solitaire model, group and reminder transport. No external calls."""

import asyncio
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from adapter import QiWeAdapter
from solitaire.llm_parser import HermesSolitaireContentParser
from solitaire.repository import ActivityRepository
from solitaire.time_resolution import resolve_time


GROUP = 'simulated-reading'
OTHER = 'simulated-other'
CREATED = datetime(2026, 9, 17, 0, tzinfo=timezone.utc)
DUE = CREATED + timedelta(hours=11, minutes=30)
APPROX = '8 点左右'
EDITED = '8 点 15 分'


class ReplyReminderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, {'QIWE_ACTIVITY_TIMEZONE': 'Asia/Shanghai'}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.adapter = QiWeAdapter(SimpleNamespace(extra={
            'pipeline_enabled': True, 'passive_pipeline_enabled': True,
            'solitaire_processor_enabled': True, 'state_dir': self.temp.name,
            'passive_allowed_groups': [GROUP, OTHER], 'passive_ack_enabled': True,
            'activity_reminder_enabled': True, 'activity_reminder_dry_run': False,
            'activity_reminder_allowed_groups': [GROUP],
        }))
        self.pipeline = self.adapter._passive_pipeline
        self.service = self.pipeline.activity_service
        self.complete = AsyncMock()
        self.service.content_parser = HermesSolitaireContentParser(SimpleNamespace(acomplete=self.complete))
        self.enterContext(patch.object(self.service, 'schedule_feishu_sync'))
        self.adapter.send = AsyncMock(return_value=SimpleNamespace(success=True, message_id="simulated-send", raw_response={"code": 0, "data": {"isSendSuccess": 1}}))

    def event(self, token=APPROX, *, minute=0, group=GROUP, author='simulated-author', created=CREATED,
              body=None, clock='', reply='今晚读书会，一起来吧！', date='今晚', name='模拟甲'):
        body = body or f'今晚读书会，{token}开始'
        self.complete.return_value = SimpleNamespace(text=json.dumps({
            'is_activity': True, 'activity_subject': '读书会', 'activity_identity': body,
            'activity_type': '', 'activity_detail': '', 'start_time': token or date,
            'time_facts': {'date_text': date, 'time_text': token, 'clock_24h': clock},
            'participant_names': [name], 'promo_text': '', 'reply_body': reply,
        }))
        return SimpleNamespace(message_kind='solitaire', text=body + '\n\n1. ' + name,
                               timestamp=CREATED + timedelta(minutes=minute), event_id=f'm{minute}',
                               message_id=f'm{minute}', group_id=group, sender_id='simulated-member',
                               raw_event_ref={'msgData': {'solitaireInfo': {
                                   'timestamp': created.timestamp(), 'authorId': author}}})

    async def snapshot(self, *args, **kwargs):
        event = self.event(*args, **kwargs)
        before = self.complete.await_count
        result = await self.pipeline.handle(event)
        self.assertEqual(self.complete.await_count, before + 1)
        await self.adapter._send_passive_ack(event, result)
        return result

    def last_text(self):
        return self.adapter.send.await_args.args[1]

    async def test_grounded_approximation_with_and_without_model_clock(self):
        for clock in ('', '20:00'):
            result = await self.snapshot(clock=clock, author='simulated-' + clock)
            self.assertEqual(result.start_time, '2026-09-17 20:00')
            self.assertEqual(result.reminder_plan['due_at'], [DUE.isoformat()])
            self.assertIn('今晚读书会，一起来吧！', self.last_text())
            self.assertIn('约 20:00', self.last_text())
            self.assertIn('19:30', self.last_text())
            self.assertNotIn('reply_body', self.service.repository.get_activity(result.activity_id))
        self.assertEqual((await self.adapter._reminder_worker.run_once(DUE)).sent, 2)
        self.assertIn('约 20:00', self.last_text())

    async def test_change_ack_opt_in_then_off_without_affecting_reschedule_or_other_groups(self):
        first = await self.snapshot('', body='今晚读书会')
        self.assertIn('今晚', self.last_text())
        self.assertIn('待确认', self.last_text())
        self.assertNotIn('补充完整日期', self.last_text())
        self.assertEqual(self.last_text().count('今晚'), 1)
        self.assertNotIn('已安排', self.last_text())
        clarified = await self.snapshot(minute=1)
        self.assertEqual(clarified.activity_id, first.activity_id)
        self.assertEqual(clarified.reminder_plan['due_at'], [DUE.isoformat()])
        self.adapter.send.assert_awaited_once()
        await self.snapshot(group=OTHER)
        self.adapter.send.reset_mock()
        self.adapter.qiwe.passive_time_change_ack_allowed_groups = [GROUP]
        await self.snapshot(EDITED, minute=2, group=OTHER, clock='20:15')
        changed = await self.snapshot(EDITED, minute=2, clock='20:15')
        self.assertEqual(changed.activity_id, first.activity_id)
        self.assertIn('已更新', self.last_text())
        self.assertIn('19:45', self.last_text())
        await self.snapshot(EDITED, minute=2, clock='20:15')
        await self.snapshot(EDITED, minute=3, clock='20:45', name='模拟乙', reply='读书会')
        stale = await self.snapshot(minute=1)
        self.assertEqual(stale.start_time, '2026-09-17 20:15')
        self.adapter.qiwe.passive_time_change_ack_allowed_groups = []
        last = await self.snapshot('九点', minute=4, clock='21:00')
        self.assertEqual(last.start_time, '2026-09-17 21:00')
        self.adapter.send.assert_awaited_once()

    async def test_unsafe_body_is_optional_and_never_promises_a_write_or_reminder(self):
        for i, (gate, value, reply) in enumerate([
            ('activity_reminder_dry_run', True, '已安排提醒，飞书写入成功'),
            ('activity_reminder_enabled', False, '今晚九点开始'),
            ('activity_reminder_allowed_groups', [OTHER], '模拟甲'),
            ('send_enabled', False, ['提醒']),
        ]):
            with patch.object(self.adapter.qiwe, gate, value):
                result = await self.snapshot(reply=reply, author=f'simulated-{i}')
                self.assertTrue(result.handled)
                self.assertIn('读书会', self.last_text())
                self.assertNotRegex(self.last_text(), '飞书|已安排|19:30|模拟甲|九点')
        event = self.event()
        self.complete.return_value = SimpleNamespace(text='invalid')
        result = await self.pipeline.handle(event)
        self.assertFalse(result.handled)
        await self.adapter._send_passive_ack(event, result)
        self.assertEqual(self.adapter.send.await_count, 4)

    async def test_later_stage_only_describes_agenda_without_scheduling(self):
        body = '今晚先吃火锅，狼人杀约晚八点'
        result = await self.snapshot('晚八点', body=body, clock='20:00', reply=body)
        self.assertIn(body, self.last_text())
        self.assertIn('第一项活动', self.last_text())
        self.assertEqual(self.last_text().count('八点'), 1)
        self.assertEqual(result.reminder_plan['state'], 'needs_confirmation')
        self.assertNotIn('已安排', self.last_text())
        self.assertFalse(self.service.due_reminders(DUE))

    async def test_approximate_suffix_and_unsafe_fallback_subject(self):
        event = self.event('8点多', body='今晚8点多开始', clock='20:00', reply='飞书写入成功')
        fields = json.loads(self.complete.return_value.text)
        fields['activity_subject'] = '模拟甲，已安排提醒，飞书写入成功'
        self.complete.return_value = SimpleNamespace(text=json.dumps(fields))
        self.adapter.qiwe.activity_reminder_dry_run = True
        result = await self.pipeline.handle(event)
        await self.adapter._send_passive_ack(event, result)
        self.assertNotRegex(self.last_text(), '已安排|飞书|模拟甲')
        self.assertIn('约 20:00', self.last_text())

    async def test_conflicting_or_incomplete_evidence_never_schedules(self):
        for source, quote, date, clock in [
            ('今晚八点左右', '八点', '今晚', '21:00'), ('明天八点左右', '八点', '明天', '20:00'),
            ('今晚七点或八点左右', '八点左右', '今晚', ''), ('今晚七点左右或八点', '七点', '今晚', '19:00'),
            ('今晚八点左右', '九点', '今晚', ''), ('今晚八点左右', '八点', '明天', ''),
            ('今晚八点十五分左右', '八点', '今晚', '20:00'), ('今晚七点或八点', '七点或八点', '今晚', ''),
            ('今晚八点集合，九点左右看电影', '九点左右', '今晚', '21:00'),
            ('今晚读书会，8点左右，或9点', '8点左右', '今晚', '20:00'),
            ('今晚火锅拼饭，狼人杀大概8点多开始', '大概8点多', '今晚', '20:00'),
        ]:
            with self.subTest(source=source, quote=quote, clock=clock):
                result = resolve_time(quote, anchor=CREATED, timezone='Asia/Shanghai', source=source,
                                      facts={'date_text': date, 'time_text': quote, 'clock_24h': clock})
                self.assertEqual(result.state, 'needs_confirmation')

    async def test_parallel_signup_and_edit_share_one_transition(self):
        first = await self.snapshot()
        records = [await self.service.content_parser.parse(self.event(EDITED, minute=1, clock='20:15', name=name))
                   for name in ('模拟甲', '模拟乙', '模拟丙')]
        results = await asyncio.gather(*(asyncio.to_thread(ActivityRepository(self.temp.name).upsert_activity, record)
                                         for record in records))
        self.assertEqual(sum(r.time_changed for r in results), 1)
        self.assertEqual({r.activity.activity_id for r in results}, {first.activity_id})
        self.assertFalse(self.service.due_reminders(DUE))
        self.assertEqual(len(self.service.due_reminders(DUE + timedelta(minutes=15))), 1)

    async def test_missed_window_and_unknown_delivery_never_replayed(self):
        await self.snapshot()
        self.adapter.send.reset_mock()
        self.adapter.send.side_effect = TimeoutError()
        self.assertEqual((await self.adapter._reminder_worker.run_once(DUE)).failed, 1)
        edited = await self.snapshot(EDITED, minute=706, clock='20:15')
        self.assertEqual(edited.reminder_plan['reason'], 'reminder_window_elapsed')
        await self.snapshot(minute=707)
        self.assertFalse(self.service.due_reminders(DUE + timedelta(minutes=18)))
        self.adapter.send.assert_awaited_once()

    async def test_distinct_threads_do_not_merge_on_title_or_clock(self):
        first = await self.snapshot()
        other = await self.snapshot(created=CREATED - timedelta(seconds=5))
        unrelated = await self.snapshot(EDITED, minute=1, clock='20:15', author='')
        self.assertEqual(len({first.activity_id, other.activity_id, unrelated.activity_id}), 3)
        self.assertEqual(len(self.service.due_reminders(DUE)), 2)

    async def test_change_ack_environment_overrides_extra_even_when_empty(self):
        for raw, expected in [(f'{GROUP}, {OTHER}', [GROUP, OTHER]), ('', [])]:
            with patch.dict(os.environ, {'QIWE_PASSIVE_TIME_CHANGE_ACK_ALLOWED_GROUPS': raw}):
                config = SimpleNamespace(extra={'passive_time_change_ack_allowed_groups': ['other-extra']})
                self.assertEqual(QiWeAdapter(config).qiwe.passive_time_change_ack_allowed_groups, expected)

    async def test_same_second_conflict_and_authorless_replay_cannot_revert(self):
        first = await self.snapshot()
        self.adapter.qiwe.passive_time_change_ack_allowed_groups = [GROUP]
        edited = await self.snapshot(EDITED, minute=1, clock='20:15')
        self.adapter.send.reset_mock()
        for minute, author in [(1, 'simulated-author'), (2, '')]:
            replay = await self.snapshot(minute=minute, author=author)
            self.assertEqual(replay.activity_id, first.activity_id)
            self.assertEqual(replay.start_time, edited.start_time)
        self.adapter.send.assert_not_awaited()
        self.assertFalse(self.service.due_reminders(DUE))
        self.assertEqual(len(self.service.due_reminders(DUE + timedelta(minutes=15))), 1)

    async def test_creation_evidence_and_stable_agenda_required_for_time_edit(self):
        first = await self.snapshot()
        different = await self.snapshot(EDITED, body=f'今晚绘画班，{EDITED}开始', minute=1, clock='20:15')
        self.assertNotEqual(first.activity_id, different.activity_id)
        for value in [None, 0, -1, True]:
            event = self.event()
            info = event.raw_event_ref['msgData']['solitaireInfo']
            info.update(timestamp=value, items=[{'timestamp': CREATED.timestamp()}])
            self.assertFalse((await self.service.content_parser.parse(event)).solitaire_thread)

    async def test_old_ledger_restarted_and_exact_confirmation_at_same_time(self):
        first = await self.snapshot()
        repo = self.service.repository
        rows = repo._load_json('activities.json', default={})
        row = rows[first.activity_id]
        row.pop('solitaire_thread')
        row['source_message_ref'] = self.event().raw_event_ref
        repo._save_json('activities.json', rows)
        self.service.repository = ActivityRepository(self.temp.name)
        self.adapter.qiwe.passive_time_change_ack_allowed_groups = [GROUP]
        self.adapter.send.reset_mock()
        for minute in [1, 2]:
            confirmed = await self.snapshot('八点', clock='20:00', minute=minute)
            self.assertEqual(confirmed.activity_id, first.activity_id)
            self.assertFalse(confirmed.approximate)
        self.adapter.send.assert_awaited_once()
        changed = await self.snapshot(EDITED, clock='20:15', minute=3)
        self.assertEqual(changed.activity_id, first.activity_id)
        self.assertEqual(changed.reminder_plan['pending_due_at'], [(DUE + timedelta(minutes=15)).isoformat()])

    async def test_location_only_edit_does_not_move_grounded_start(self):
        first = await self.snapshot(body='今晚读书会，地点：南门，8 点左右开始')
        second = await self.snapshot(body='今晚读书会，地点：北门，8 点左右开始', minute=1, clock='21:00')
        self.assertEqual(second.activity_id, first.activity_id)
        self.assertEqual(second.start_time, first.start_time)
        self.assertEqual(second.reminder_plan['pending_due_at'], [DUE.isoformat()])

    async def test_no_space_signup_time_and_unsafe_reply_fragments(self):
        event = self.event('八点左右', body='今晚读书会', clock='20:00')
        event.text = '今晚读书会\n1.模拟甲八点左右到'
        result = await self.pipeline.handle(event)
        self.assertEqual(result.reminder_plan['state'], 'needs_confirmation')
        for i, (source, reply) in enumerate([
            ('今晚读书会，20组，15分钟', '20:15'),
            ('今晚先吃火锅，狼人杀', '先狼人杀，再火锅'),
            ('今晚火锅或狼人杀', '先火锅，再狼人杀'),
            ('今晚火锅或狼人杀', '先吃火锅，然后再玩狼人杀'),
            ('今晚先吃火锅，狼人杀约晚八点', '先玩狼人杀，再吃火锅'),
            ('今晚先吃火锅，狼人杀约晚八点', '狼人杀，火锅'),
            ('今晚先吃火锅，狼人杀约晚八点', '火锅晚八点'),
            ('今晚先吃火锅，狼人杀约晚八点', '狼人杀晚八点'),
            ('今晚读书会，已安排提醒', '已 安 排 提 醒'),
        ]):
            with self.subTest(reply=reply):
                result = await self.snapshot('', body=source, reply=reply, author=f'simulated-reply-{i}')
                self.assertFalse(result.reply_body)
                self.assertNotIn(reply, self.last_text())

    async def test_offsets_are_independent_and_claim_changes_pending_times(self):
        repo = self.service.repository
        repo.reminder_policy.default = ['30m', '15m']
        first = await self.snapshot()
        job, = self.service.due_reminders(DUE)
        self.assertTrue(repo.mark_reminder_sending(job.job_id, now=DUE))
        pending = [(DUE + timedelta(minutes=15)).isoformat()]
        self.assertEqual(repo.get_activity(first.activity_id)['reminder_plan']['pending_due_at'], pending)
        repo.mark_reminder_sent(job.job_id, {'success': True, 'dry_run': False})
        self.assertEqual(repo.get_activity(first.activity_id)['reminder_plan']['pending_due_at'], pending)
        edited = await self.snapshot(EDITED, minute=691, clock='20:15')
        self.assertEqual(edited.reminder_plan['pending_due_at'], [(DUE + timedelta(minutes=30)).isoformat()])
        self.assertFalse(self.service.due_reminders(DUE + timedelta(minutes=15)))
        self.assertEqual((await self.adapter._reminder_worker.run_once(DUE + timedelta(minutes=30))).sent, 1)

    async def test_mixed_plan_only_announces_confirmed_pending_offsets(self):
        repo = self.service.repository
        repo.reminder_policy.default = ['30m', '15m']
        first = await self.snapshot()
        job, = self.service.due_reminders(DUE)
        self.assertTrue(repo.mark_reminder_sending(job.job_id, now=DUE))
        for state in ('sending', 'needs_reconciliation'):
            plan = repo.get_activity(first.activity_id)['reminder_plan']
            self.assertEqual(plan['state'], state)
            result = SimpleNamespace(reminder_plan=plan, start_time=first.start_time)
            text = self.adapter._passive_ack_text(result, group_id=GROUP)
            self.assertIn('19:45', text)
            self.assertNotIn('19:30', text)
            self.assertNotIn('已安排', self.adapter._passive_ack_text(result, group_id=OTHER))
            plan.pop('pending_due_at')
            self.assertNotIn('已安排', self.adapter._passive_ack_text(result, group_id=GROUP))
            if state == 'sending':
                repo.mark_reminder_failed(job.job_id, {'success': False})

    async def test_split_ledger_protects_history_without_combining_distinct_agendas(self):
        repo = self.service.repository
        for status in ('sending', 'ambiguous', 'sent', 'pending'):
            with self.subTest(status=status):
                first = await self.snapshot(author=status)
                job_id, = first.reminder_plan['job_ids']
                if status != 'pending':
                    self.assertTrue(repo.mark_reminder_sending(job_id, now=DUE))
                    if status == 'sent':
                        repo.mark_reminder_sent(job_id, {'success': True, 'dry_run': False})
                    elif status == 'ambiguous':
                        repo.mark_reminder_failed(job_id, {'success': False})
                # An earlier version stored the same thread under two IDs.
                rows = repo._load_json('activities.json', default={})
                current = '0-current-' + status
                row = dict(rows[first.activity_id], activity_id=current, reminder_plan={})
                rows[first.activity_id].pop('solitaire_thread')
                rows[first.activity_id]['source_message_ref'] = self.event(author=status).raw_event_ref
                repo._save_json('activities.json', {current: row, **rows})
                edited = await self.snapshot(EDITED, clock='20:15', minute=691, author=status)
                pending = edited.reminder_plan.get('pending_due_at', [])
                self.assertEqual(len(pending), int(status == 'pending'))
                if status in ('sending', 'ambiguous'):
                    self.assertEqual(edited.reminder_plan['state'], 'needs_reconciliation')
                old = repo._load_json('reminders.json', default={})[job_id]
                self.assertEqual(repo._reminder_status(old), 'cancelled' if status == 'pending' else status)
                other = await self.snapshot(EDITED, body=f'今晚绘画班，{EDITED}开始',
                                            clock='20:15', minute=692, author=status)
                self.assertTrue(other.reminder_plan['pending_due_at'])

    async def test_1931_edit_cannot_bypass_delivery_history(self):
        repo = self.service.repository
        for status in ['sending', 'sent', 'ambiguous', 'pending_retry']:
            with self.subTest(status=status):
                first = await self.snapshot(author=status)
                job_id, = first.reminder_plan['job_ids']
                if status == 'pending_retry':
                    ledger = repo._load_json('reminders.json', default={})
                    ledger[job_id]['status'] = 'pending_retry'
                    repo._save_json('reminders.json', ledger)
                else:
                    self.assertTrue(repo.mark_reminder_sending(job_id, now=DUE))
                    if status == 'sent':
                        repo.mark_reminder_sent(job_id, {'success': True, 'dry_run': False})
                    if status == 'ambiguous':
                        repo.mark_reminder_failed(job_id, {'success': False})
                edited = await self.snapshot(EDITED, minute=691, clock='20:15', author=status)
                self.assertEqual(edited.activity_id, first.activity_id)
                self.assertFalse(edited.reminder_plan.get('pending_due_at'))
                self.assertFalse(self.service.due_reminders(DUE + timedelta(minutes=15)))
                self.assertIn(job_id, repo._load_json('reminders.json', default={}))

    async def test_unattempted_1931_edit_and_missed_1946_window_are_distinct(self):
        for minute, count in [(691, 1), (706, 0)]:
            await self.snapshot(author=str(minute))
            edited = await self.snapshot(EDITED, minute=minute, clock='20:15', author=str(minute))
            self.assertEqual(len(edited.reminder_plan['due_at']), count)
            self.assertEqual((await self.adapter._reminder_worker.run_once(DUE + timedelta(minutes=16))).sent, count)

    async def test_publication_date_is_not_an_activity_date_in_full_quotes(self):
        for source, date, expected in [
            ('今晚发布，明晚约八点', '明晚', '2026-09-18 20:00'),
            ('今晚发布，明晚约八点', '', '2026-09-18 20:00'),
            ('今晚发布，明晚约八点', '今晚', ''),
            ('今晚发布，晚上约八点', '今晚', ''),
            ('今晚发布，明晚或后天晚上约八点', '明晚', ''),
            ('今晚或明晚约八点', '明晚', ''),
            ('今晚读书会，明晚约八点', '明晚', ''),
        ]:
            for clock in ('', '20:00'):
                with self.subTest(source=source, date=date, clock=clock):
                    result = resolve_time(source, anchor=CREATED, timezone='Asia/Shanghai', source=source,
                                          facts={'date_text': date, 'time_text': '八点', 'clock_24h': clock})
                    self.assertEqual(result.expression, source)
                    self.assertEqual(result.start_time, expected)
                    self.assertEqual(result.approximate, bool(expected))

    async def test_clock_role_alternatives_and_dayparts_with_both_model_outputs(self):
        cases = [
            ('今晚，先报名，八点左右开始', '今晚', '八点', '20:00', '2026-09-17 20:00'),
            ('今晚地点北门，大家八点左右集合', '今晚', '八点', '20:00', '2026-09-17 20:00'),
            ('今晚先吃火锅，八点左右开饭', '今晚', '八点', '20:00', '2026-09-17 20:00'),
            ('明天约晚上八点', '明天', '八点', '20:00', '2026-09-18 20:00'),
            ('明天晚上约八点', '明天', '八点', '20:00', '2026-09-18 20:00'),
            ('今天发布，明晚八点左右', '明晚', '八点', '20:00', '2026-09-18 20:00'),
            ('今晚发布，明晚约八点', '明晚', '八点', '20:00', '2026-09-18 20:00'),
            ('今晚读书会，明晚约八点', '今晚', '八点', '20:00', ''),
            ('今晚读书会，上午约八点', '今晚', '八点', '20:00', ''),
            ('明天早晨20点左右', '明天', '早晨20点', '20:00', ''),
            ('今晚十二点左右', '今晚', '十二点', '12:00', ''),
            ('今晚约八点一刻', '今晚', '八点一刻', '20:01', ''),
            ('今晚约八点三刻', '今晚', '八点三刻', '20:03', ''),
            ('今晚七点左右/八点', '今晚', '七点', '19:00', ''),
            ('今晚七点、八点左右二选一', '今晚', '七点', '19:00', ''),
        ]
        for source in ['今晚七点/八点左右', '今晚七点、八点左右二选一', '今晚八点左右开始或九点',
                       '今晚八点左右，时间待定', '今晚七点吃饭，八点左右观影', '今晚聚餐后看电影，八点左右开始',
                       '今晚报名截止约八点', '今晚八点左右结束']:
            cases.append((source, '今晚', '八点', '20:00', ''))
        for source, date, token, selected, expected in cases:
            for clock in ('', selected):
                with self.subTest(source=source, clock=clock):
                    result = resolve_time(token, anchor=CREATED, timezone='Asia/Shanghai', source=source,
                                          facts={'date_text': date, 'time_text': token, 'clock_24h': clock})
                    self.assertEqual(result.start_time, expected)
                    self.assertEqual(result.approximate, bool(expected))
