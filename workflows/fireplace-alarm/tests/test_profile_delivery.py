"""Exercise the actual administrator, listener callback and worker loops offline."""

import errno
import hashlib
import io
import stat
import queue
import shlex
import subprocess
import sys
import json
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from test_alarm import anan_once, binding, control, dispatch, listen, state, report, SMOKE, CO, TEXT, dp


class ProfileDelivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'alarm.db'
        self.now = state.now_ms() - 10
        self.targets = {'erhua': 'qiwe:community-fixture', 'anan': 'wecom:work-fixture'}
        self.db = state.connect(self.path, create=True)
        self.addCleanup(self.db.close)
        state.initialize(self.db, self.now)
        for p in state.PROFILES:
            self.admin('mount', p)
            self.admin('grant', p)

    def resolve(self, profile, now):
        return profile + '-verified', self.now + 90_000, self.targets[profile]

    def admin(self, *args, offset=0):
        control.main(args, path=self.path, clock=lambda: self.now + offset, resolve=self.resolve)

    def push(self, *points, offset):
        listen.on_report(self.db, points, lambda: self.now + offset)

    def claim(self, profile='erhua', offset=100):
        return state.claim(self.db, profile, self.now + offset)

    def deliver(self, job, offset, launch=None):
        return dispatch.deliver(self.db, job, TEXT, resolve=self.resolve, clock=lambda: self.now + offset,
                                launch=launch or Mock(), collect=lambda *_: ('accepted', 'platform-fixture'))

    def tickets(self):
        return self.db.execute('SELECT * FROM anan_once ORDER BY rowid').fetchall()

    def create_ticket(self, offset=None, *, db=None, resolve=None, launch=None):
        """Exercise the actual worker against a local, simulated Hermes command."""
        conn = db if db is not None else self.db
        child = MagicMock(returncode=0)
        child.communicate.return_value = (b'Created job: simulated-job\n', None)
        start = launch if launch is not None else Mock(return_value=child)
        local_state = SimpleNamespace(**vars(state))
        if offset is not None:
            local_state.now_ms = lambda: self.now + offset
        local_binding = SimpleNamespace(**vars(binding))
        local_binding.resolve = resolve or self.resolve
        runner = SimpleNamespace(Popen=start, PIPE=subprocess.PIPE, DEVNULL=subprocess.DEVNULL,
                                 TimeoutExpired=subprocess.TimeoutExpired)
        with patch.multiple(anan_once, ROOT=self.path.parent, binding=local_binding,
                            state=local_state, subprocess=runner):
            return anan_once.create_next(conn)

    def release_ticket(self, ticket, offset, send):
        """Only the temporary profile can provide native job evidence in the test."""
        profile = self.path.parent / 'profile'
        (profile / 'cron').mkdir(parents=True, exist_ok=True)
        token = ticket['token']
        job = dict(id='simulated-job', name='fireplace-' + token, deliver=self.targets['anan'],
                   failure_deliver='local', no_agent=True, script=binding.WRAPPER,
                   schedule={'kind': 'once'}, repeat={'times': 1}, workdir=str(self.path.parent / token))
        (profile / 'cron/jobs.json').write_text(json.dumps({'jobs': [job]}))
        with patch.multiple(anan_once, ROOT=self.path.parent, PROFILE=profile), \
             patch.object(binding, 'resolve', self.resolve), patch.object(state, 'now_ms', return_value=self.now + offset):
            anan_once.release(self.db, token, TEXT, SimpleNamespace(sendall=send))

    def test_native_ticket_fences_lost_handoff_and_cannot_confirm_qiwe(self):
        self.push(dp(CO, 'alarm', self.now + 1), dp(SMOKE, 'alarm', self.now + 1), offset=2)
        child = MagicMock(returncode=0)
        child.communicate.return_value = (b'Created job: simulated-job\n', None)
        launch = Mock(return_value=child)
        self.assertTrue(self.create_ticket(3, launch=launch))
        row, = self.tickets()
        self.assertEqual((row['phase'], row['hazards']), ('created', 3))
        command, = launch.call_args.args
        self.assertEqual(command[1:5], ['-p', 'anan', 'cron', 'create'])
        for flag, value in [('--repeat', '1'), ('--deliver', self.targets['anan']),
                            ('--failure-deliver', 'local'), ('--script', binding.WRAPPER),
                            ('--workdir', str(self.path.parent / row['token']))]:
            self.assertEqual(command[command.index(flag) + 1], value)
        self.assertIn('--no-agent', command)
        send = Mock(side_effect=BrokenPipeError())
        with self.assertRaises(BrokenPipeError):
            self.release_ticket(row, 4, send)
        state.initialize(self.db, self.now + 5)
        self.release_ticket(row, 6, send)
        self.assertFalse(self.create_ticket(7, launch=launch))
        launch.assert_called_once()
        send.assert_called_once()
        self.assertIn('当班同事', send.call_args.args[0].decode())
        self.assertEqual(self.tickets()[0]['phase'], 'released')
        self.assertEqual(control.latest_incident(self.db)['routes'], {'anan': [], 'erhua': []})

    def test_independent_channel_latency_and_revocation_while_receipt_blocked(self):
        stop, release, got_both = threading.Event(), threading.Event(), threading.Event()
        launched = {}
        def launch(profile, target, text):
            launched[profile] = time.monotonic_ns()
            self.assertEqual(target, self.targets[profile])
            self.assertEqual('当班同事' in text, profile == 'anan')
            if len(launched) == 2:
                got_both.set()
            return profile
        def create(command, **kwargs):
            self.assertEqual(command[1:5], ['-p', 'anan', 'cron', 'create'])
            with closing(state.connect(self.path)) as db:
                row, = db.execute("SELECT * FROM anan_once").fetchall()
            launch('anan', command[command.index('--deliver') + 1], anan_once.content(row, TEXT))
            child = MagicMock(returncode=0)
            def wait(timeout):
                self.assertTrue(release.wait(5))
                return b'Created job: simulated-job\n', None
            child.communicate.side_effect = wait
            return child
        def worker():
            with closing(state.connect(self.path)) as db:
                while not stop.is_set():
                    if self.create_ticket(db=db, launch=create):
                        return
                    stop.wait(0.01)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(worker), pool.submit(dispatch.serve, 'erhua', path=self.path,
                       stop=stop.is_set, resolve=self.resolve, launch=launch,
                       poll=lambda *_: ('accepted', '123'), verify_late=lambda: [])]
            try:
                stamps = []
                def callback(points):
                    stamps.append(time.monotonic_ns())
                    listen.on_report(self.db, points)
                consumer = Mock()
                event = report([dp(SMOKE, 'alarm', state.now_ms())])
                listen.subscription.process(consumer, event, None, 'test-fireplace', callback, decrypt=lambda x, _: x)
                consumer.acknowledge.assert_called_once_with(event)
                self.assertTrue(got_both.wait(2))
                elapsed = {p: round((t - stamps[0]) / 1e6, 3) for p, t in launched.items()}
                self.assertTrue(all(0 <= ms <= 2000 for ms in elapsed.values()), elapsed)
                print('simulated callback→channel (ms):', elapsed)
                self.admin('unmount', 'anan', offset=500)
                # Observe persistence before allowing the other receipt to return.
                sql = """SELECT receipt FROM deliveries WHERE profile='erhua'
                         AND status='accepted' AND launched_at<=completed_at"""
                deadline = time.monotonic() + 2
                while not self.db.execute(sql).fetchone() and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertEqual([r[0] for r in self.db.execute(sql)], ['123'])
                self.assertEqual(self.tickets()[0]['phase'], 'creating')
                self.assertFalse(release.is_set())
            finally:
                stop.set()
                release.set()
            for f in futures:
                f.result()
        self.assertEqual(self.db.execute("SELECT count(*) FROM deliveries WHERE status='accepted' AND launched_at<=completed_at").fetchone()[0], 1)
        row, = self.tickets()
        self.assertEqual(row['phase'], 'created')
        send = Mock()
        self.release_ticket(row, 501, send)
        send.assert_not_called()

    def test_unmount_revoke_remount_never_inherit_and_listener_continues(self):
        cases = [(p, action) for p in state.PROFILES for action in ('unmount', 'revoke')]
        for i, (role, action) in enumerate(cases):
            base = 10_000 * i
            self.push(dp(CO, 'alarm', self.now + base + 2), offset=base + 2)
            self.assertEqual(self.deliver(self.claim(offset=base + 3), base + 3), 'accepted')
            self.assertTrue(self.create_ticket(base + 3))
            self.push(dp(CO, 'normal', self.now + base + 4), offset=base + 4)
            self.push(dp(SMOKE, 'alarm', self.now + base + 10), offset=base + 10)
            job = self.claim(offset=base + 11)
            self.admin(action, role, offset=base + 12)
            launch = Mock()
            if role == 'erhua':
                self.assertEqual(self.deliver(job, base + 13, launch), 'suppressed')
                self.assertTrue(self.create_ticket(base + 13))
                self.assertEqual(self.tickets()[-1]['phase'], 'created')
            else:
                self.assertTrue(self.create_ticket(base + 13, launch=launch))
                self.assertEqual(self.tickets()[-1]['phase'], 'suppressed')
                self.assertEqual(self.deliver(job, base + 13), 'accepted')
            if action == 'unmount':
                self.admin('mount', role, offset=base + 14)
            self.assertIsNone(self.claim(role, base + 15))
            self.admin('grant', role, offset=base + 16)
            self.assertFalse(self.create_ticket(base + 17, launch=launch))
            self.assertEqual(self.deliver(job, base + 17, launch), 'suppressed')
            self.assertIsNone(self.claim(role, base + 18))
            launch.assert_not_called()
            self.push(dp(SMOKE, 'normal', self.now + base + 20), offset=base + 20)
            self.assertIsNone(self.claim(role, base + 21))
            self.push(dp(CO, 'alarm', self.now + base + 30), offset=base + 30)
            self.assertEqual(self.deliver(self.claim(offset=base + 31), base + 31), 'accepted')
            self.assertTrue(self.create_ticket(base + 31))
            self.assertEqual(self.tickets()[-1]['phase'], 'created')
            self.push(dp(CO, 'normal', self.now + base + 40), offset=base + 40)

    def test_drill_fresh_once_across_concurrent_callbacks_and_restart(self):
        self.admin('drill', '--seconds', '1', offset=20)
        def check(offset):
            return dp('checking_result', 'check_success', self.now + offset)
        self.push(check(19), offset=21)
        self.assertIsNone(self.claim())
        def press(offset):
            with closing(state.connect(self.path)) as db:
                listen.on_report(db, [check(offset)], lambda: self.now + 50)
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(press, (40, 40, 41)))
        state.initialize(self.db, self.now + 80)
        launch = Mock()
        job = self.claim()
        self.assertEqual(self.deliver(job, 101, launch), 'accepted')
        self.assertEqual(self.deliver(job, 102, launch), 'suppressed')
        self.assertIsNone(self.claim(offset=103))
        launch.assert_called_once()
        self.assertTrue(launch.call_args.args[2].startswith('测试｜非警报'))
        self.assertTrue(self.create_ticket(104))
        row, = self.tickets()
        send = Mock()
        self.release_ticket(row, 105, send)
        self.release_ticket(row, 106, send)
        send.assert_called_once()
        self.assertTrue(send.call_args.args[0].decode().startswith('测试｜非警报'))
        self.assertFalse(self.create_ticket(107))
        self.admin('drill', '--seconds', '1', offset=200)
        self.push(check(1000), offset=1200)
        self.assertIsNone(self.claim(offset=1200))
        self.assertEqual(self.db.execute('SELECT count(*) FROM self_checks').fetchone()[0], 4)

    def test_drill_loses_to_same_batch_and_intervening_danger_or_expiry(self):
        self.admin('drill', '--seconds', '1')
        self.push(dp('checking_result', 'check_success', self.now + 1), offset=2)
        job = self.claim(offset=3)
        launch = Mock()
        # The press is inside the drill window. Anan's ticket survives the
        # window but is suppressed by danger before its body is handed off.
        self.assertTrue(self.create_ticket(1000))
        ticket, = self.tickets()
        self.assertEqual(ticket['phase'], 'created')
        self.push(dp(CO, 'alarm', self.now + 1001), offset=1001)
        self.release_ticket(ticket, 1002, launch)
        self.assertEqual(self.tickets()[0]['phase'], 'suppressed')
        self.assertEqual(self.deliver(job, 1002, launch), 'suppressed')
        launch.assert_not_called()
        with self.assertRaises(ValueError):
            self.admin('drill', '--seconds', '1', offset=1100)
        self.push(dp('checking_result', 'check_success', self.now + 1101), offset=1101)
        self.push(dp('checking_result', 'check_success', self.now + 1102), dp(SMOKE, 'alarm', self.now + 1102), offset=1102)
        job = self.claim(offset=1103)
        self.assertEqual((job['kind'], job['hazards']), ('alarm', 3))
        self.assertEqual(self.db.execute('SELECT count(*) FROM drill_routes').fetchone()[0], 1)
        self.assertEqual([t['kind'] for t in self.tickets()], ['drill', 'alarm', 'alarm'])

    def test_verified_fixed_group_proof_rejects_target_profile_expiry_and_identity_drift(self):
        group = 'qiwe:community-fixture'
        profile = self.path.parent.resolve() / 'erhua'
        profile.mkdir()
        routes = profile / 'routes.json'
        row = dict(profile='erhua', group=binding.GROUPS['erhua'], target=group,
                   proactive_verified=True, expires=self.now + 100)
        for name, key in [('.env', 'env_sha256'), ('config.yaml', 'config_sha256')]:
            (profile / name).write_bytes(b'simulated')
            row[key] = hashlib.sha256(b'simulated').hexdigest()
        meta = Mock(st_mode=stat.S_IFREG | 0o600, st_uid=0)
        with patch.object(binding, 'PROFILE', profile), patch.object(binding, 'ROUTES', routes), patch.object(
                binding, 'COMMUNITY_SHA256', hashlib.sha256(group.encode()).hexdigest()), patch.object(
                binding.os, 'fstat', return_value=meta):
            routes.write_text(json.dumps({'erhua': row}))
            self.assertEqual(binding.resolve('erhua', self.now)[2], group)
            before = tuple(self.db.execute("SELECT * FROM mounts WHERE profile='erhua'").fetchone())
            for uid, mode in [(501, 0o600), (0, 0o620), (0, 0o602)]:
                meta.st_uid, meta.st_mode = uid, stat.S_IFREG | mode
                with self.assertRaises(binding.Unavailable):
                    control.main(['grant', 'erhua'], path=self.path, clock=lambda: self.now, resolve=binding.resolve)
                self.assertEqual(tuple(self.db.execute("SELECT * FROM mounts WHERE profile='erhua'").fetchone()), before)
            meta.st_uid, meta.st_mode = 0, stat.S_IFREG | 0o600
            with self.assertRaises(binding.Unavailable):
                binding.resolve('erhua', self.now + 100)
            for change in [dict(profile='anan'), dict(target='qiwe:other'), dict(proactive_verified=False), dict(expires=2**63)]:
                routes.write_text(json.dumps({'erhua': dict(row, **change)}))
                with self.assertRaises(binding.Unavailable):
                    binding.resolve('erhua', self.now)
            routes.write_text(json.dumps({'erhua': row}))
            (profile / '.env').write_bytes(b'changed account')
            with self.assertRaises(binding.Unavailable):
                binding.resolve('erhua', self.now)

    def test_unmount_waits_for_initiation_but_not_for_receipt(self):
        self.push(dp(SMOKE, 'alarm', self.now + 5), offset=5)
        job = self.claim()
        entering, proceed, revoking, revoked, waiting = (threading.Event() for _ in range(5))
        def launch(*_):
            entering.set()
            self.assertTrue(proceed.wait(2))
            self.assertFalse(revoked.is_set())
        def collect(*_):
            waiting.set()
            self.assertTrue(revoked.wait(2))
            return 'unknown', 'simulated lost receipt'
        def sender():
            with closing(state.connect(self.path)) as db:
                return dispatch.deliver(db, job, TEXT, resolve=self.resolve, clock=lambda: self.now + 100,
                                        launch=launch, collect=collect)
        def unmount():
            revoking.set()
            self.admin('unmount', 'erhua', offset=101)
            revoked.set()
        with ThreadPoolExecutor(max_workers=2) as pool:
            sent = pool.submit(sender)
            self.assertTrue(entering.wait(2))
            stopped = pool.submit(unmount)
            self.assertTrue(revoking.wait(2))
            try:
                self.assertFalse(revoked.wait(0.05))
            finally:
                proceed.set()
            stopped.result()
            self.assertEqual(sent.result(), 'unknown')
        launch_again = Mock()
        self.assertEqual(self.deliver(job, 102, launch_again), 'suppressed')
        launch_again.assert_not_called()
        state.initialize(self.db, self.now + 105)
        self.assertEqual(tuple(self.db.execute('SELECT status,receipt FROM deliveries').fetchone()),
                         ('unknown', 'simulated lost receipt'))

    def test_binding_failure_never_falls_back_and_blocks_old_entries(self):
        self.push(dp(SMOKE, 'alarm', self.now + 3), offset=3)
        launch = Mock()
        self.assertTrue(self.create_ticket(100, resolve=Mock(side_effect=binding.Unavailable()), launch=launch))
        self.assertEqual(self.tickets()[0]['phase'], 'suppressed')
        launch.assert_not_called()
        self.admin('grant', 'anan', offset=101)
        self.assertFalse(self.create_ticket(102))
        self.assertIsNone(self.claim('anan', 102))
        self.assertEqual(self.deliver(self.claim(), 103), 'accepted')
        with patch.object(binding, 'ROUTES', self.path.with_name('missing')), redirect_stdout(io.StringIO()) as out:
            control.main(['status'], path=self.path)
            self.assertTrue(all(not p['enabled'] for p in json.loads(out.getvalue())['profiles']))
        self.assertFalse(binding.fixed_community('qiwe:private-fixture'))
        with self.assertRaises(binding.Unavailable):
            dispatch._launch('anan', 'wecom:work-fixture', 'fixture')


    def test_grant_idempotence_and_device_time_eligibility(self):
        self.admin('revoke', 'anan', offset=10)
        self.admin('grant', 'anan', offset=30)
        self.push(dp(SMOKE, 'alarm', self.now + 20), offset=40)
        self.assertIsNone(self.claim('anan', 40))
        self.assertEqual(self.deliver(self.claim('erhua', 40), 40), 'accepted')
        self.admin('grant', 'erhua', offset=41)
        self.push(dp(SMOKE, 'alarm', self.now + 20), offset=42)
        self.assertIsNone(self.claim('anan', 42))
        self.push(dp(SMOKE, 'alarm', self.now + 20), dp(CO, 'alarm', self.now + 43), offset=45)
        job = self.claim('erhua', 45)
        self.assertEqual((job['hazards'], job['ordinal']), (3, 2))
        self.assertEqual(self.deliver(job, 46), 'accepted')
        ticket, = self.tickets()
        self.assertEqual((ticket['hazards'], ticket['reported_at']), (2, self.now + 43))
        self.assertTrue(self.create_ticket(46))
        self.assertEqual(self.tickets()[0]['phase'], 'created')

    def test_grant_samples_transaction_time_after_proof(self):
        self.admin('revoke', 'anan')
        for expiry in (10, 20):
            offset = [0]
            def resolve(profile, now):
                offset[0] = 10
                return 'proof', self.now + expiry, self.targets[profile]
            def grant():
                control.main(['grant', 'anan'], path=self.path, clock=lambda: self.now + offset[0], resolve=resolve)
            if expiry == 10:
                with self.assertRaises(ValueError):
                    grant()
            else:
                grant()
                self.assertEqual(self.db.execute("SELECT since FROM mounts WHERE profile='anan'").fetchone()[0], self.now + 10)

    def test_stale_alarm_does_not_cancel_drill_but_real_transient_danger_does(self):
        self.admin('drill', '--seconds', '10')
        self.push(dp(CO, 'normal', self.now + 10), dp('checking_result', 'check_success', self.now + 10), offset=11)
        self.push(dp(CO, 'alarm', self.now + 9), offset=12)
        self.assertTrue(self.create_ticket(12))
        ticket, = self.tickets()
        send = Mock()
        self.release_ticket(ticket, 12, send)
        send.assert_called_once()
        job = self.claim('erhua', 12)
        self.push(dp(CO, 'alarm', self.now + 13), offset=13)
        self.push(dp(CO, 'normal', self.now + 14), offset=14)
        self.assertEqual(self.deliver(job, 15), 'suppressed')
        self.assertIsNone(self.claim('erhua', 16))
        self.assertEqual(self.db.execute("SELECT status FROM drill_routes WHERE profile='erhua'").fetchone()[0], 'suppressed')

    def test_oversized_timestamp_does_not_roll_back_real_alarm(self):
        self.admin('drill', '--seconds', '10')
        consumer = Mock()
        event = report([dp(SMOKE, 'alarm', self.now + 10), dp('checking_result', 'check_success', 2**80)])
        listen.subscription.process(consumer, event, None, 'test-fireplace', lambda points: self.push(*points, offset=11), decrypt=lambda x, _: x)
        consumer.acknowledge.assert_called_once_with(event)
        self.assertEqual(self.claim()['hazards'], 1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM self_checks').fetchone()[0], 0)

    def test_suppressed_middle_reservation_preserves_later_receipt_and_cap(self):
        self.push(dp(SMOKE, 'alarm', self.now + 1), offset=1)
        self.assertEqual(self.deliver(self.claim(offset=2), 2), 'accepted')
        middle = self.claim(offset=30002)
        self.push(dp(SMOKE, 'alarm', self.now + 30100), offset=30101)
        last = self.claim(offset=60002)
        self.assertEqual(self.deliver(last, 60003), 'accepted')
        self.assertEqual(self.deliver(middle, 60004), 'suppressed')
        self.assertIsNone(self.claim(offset=89000))
        rows = self.db.execute('SELECT ordinal,status,receipt FROM deliveries ORDER BY ordinal').fetchall()
        self.assertEqual([r['status'] for r in rows], ['accepted', 'suppressed', 'accepted'])
        self.assertEqual(rows[-1]['receipt'], 'platform-fixture')

    def test_same_mask_new_timestamp_replans_before_launch(self):
        self.push(dp(CO, 'alarm', self.now + 10), offset=10)
        old = self.claim(offset=11)
        self.push(dp(CO, 'alarm', self.now + 12), offset=12)
        launch = Mock()
        self.assertEqual(self.deliver(old, 13, launch), 'accepted')
        self.assertEqual((old['reported_at'], old['ordinal']), (self.now+12, 1))
        self.assertEqual(launch.call_args.args[2], dispatch.render(old, TEXT))
        self.assertIsNone(self.claim(offset=14))

    def test_new_alarm_and_late_acceptance_each_supersede_reserved_recovery(self):
        self.push(dp(CO, 'alarm', self.now + 1), offset=1)
        self.deliver(self.claim(offset=2), 2)
        self.push(dp(CO, 'normal', self.now + 3), offset=3)
        old = self.claim(offset=4)
        self.push(dp(SMOKE, 'alarm', self.now + 5), offset=5)
        self.assertEqual(self.deliver(old, 6), 'suppressed')
        new = self.claim(offset=7)
        started = dispatch.start(self.db, new, TEXT, self.resolve, Mock(), lambda: self.now + 8)
        self.push(dp(SMOKE, 'normal', self.now + 9), offset=9)
        self.assertIsNone(self.claim(offset=10))
        dispatch.complete(self.db, started, lambda *_: ('accepted', 'newer'), lambda: self.now + 11)
        self.assertEqual(self.claim(offset=13)['incident'], 2)

    def test_launch_eio_consumes_slot_even_after_restart(self):
        self.push(dp(SMOKE, 'alarm', self.now + 1), offset=1)
        job = self.claim(offset=2)
        with patch.object(binding, 'fixed_community', return_value=True), patch.object(dispatch.subprocess, 'Popen', side_effect=OSError(errno.EIO, 'simulated')):
            self.assertEqual(self.deliver(job, 3, dispatch._launch), 'unknown')
        with closing(state.connect(self.path)) as db:
            state.initialize(db, self.now + 10)
            self.assertIsNone(state.claim(db, 'erhua', self.now + 12))
            self.assertEqual(tuple(db.execute('SELECT status,retry_at FROM deliveries').fetchone()), ('unknown', None))
            self.assertEqual(state.claim(db, 'erhua', self.now + 40000)['ordinal'], 2)

    def test_status_does_not_create_or_upgrade_database(self):
        path = self.path.with_name('old.db')
        for readiness in ('not_initialized', 'not_initialized', 'upgrade_required'):
            before = path.read_bytes() if path.exists() else None
            with redirect_stdout(io.StringIO()) as out:
                control.main(['status'], path=path, resolve=self.resolve)
            result = json.loads(out.getvalue())
            self.assertEqual(result['database'], readiness)
            self.assertFalse(any(p['enabled'] for p in result['profiles']))
            self.assertEqual(path.read_bytes() if path.exists() else None, before)
            if before is None:
                path.touch()
            elif before == b'':
                with closing(state.connect(path)) as db:
                    db.execute('CREATE TABLE installation(id INTEGER)')

    def test_blocked_proof_or_start_allows_other_channel_and_ingress(self):
        for phase in ('proof', 'start'):
            with self.subTest(phase=phase):
                entered, release = threading.Event(), threading.Event()
                def delay():
                    entered.set()
                    self.assertTrue(release.wait(5))
                def blocked():
                    def resolve(profile, now):
                        if phase == 'proof':
                            delay()
                        return self.resolve(profile, now)
                    def launch(*args, **kwargs):
                        if phase == 'start':
                            delay()
                        child = MagicMock(returncode=0)
                        child.communicate.return_value = (b'Created job: simulated-job\n', None)
                        return child
                    with closing(state.connect(self.path)) as db:
                        return self.create_ticket(at-self.now, db=db, resolve=resolve, launch=launch)
                at = self.now + (10 if phase == 'proof' else 100)
                self.push(dp(CO, 'alarm', at), offset=at-self.now)
                with ThreadPoolExecutor(max_workers=1) as pool:
                    future = pool.submit(blocked)
                    try:
                        self.assertTrue(entered.wait(2))
                        start = time.monotonic()
                        stamp = at + 1
                        self.push(dp(CO, 'alarm', stamp), offset=stamp-self.now)
                        launched = []
                        self.assertEqual(self.deliver(self.claim('erhua', stamp-self.now), stamp-self.now,
                                                      lambda *_: launched.append(time.monotonic())), 'accepted')
                        self.assertLess(launched[0] - start, 2)
                    finally:
                        release.set()
                    self.assertTrue(future.result())
                    self.assertEqual(self.tickets()[-1]['phase'], 'created')
                    self.assertFalse(self.create_ticket(stamp-self.now))
                stamp = at + 2
                self.push(dp(CO, 'normal', stamp), offset=stamp-self.now)

    def test_pending_drill_receipt_does_not_block_same_profile_evacuation(self):
        waiting, release, alarm, stop = (threading.Event() for _ in range(4))
        self.admin('drill', '--seconds', '10')
        self.push(dp('checking_result', 'check_success', self.now + 1), offset=2)
        times = []
        def launch(profile, target, text):
            if '紧急撤离' in text:
                times.append(time.monotonic())
                alarm.set()
            return text
        def collect(text, *_):
            if text.startswith('测试'):
                waiting.set()
                if not release.is_set():
                    return None
            return 'accepted', 'fixture'
        with ThreadPoolExecutor(max_workers=1) as pool:
            worker = pool.submit(dispatch.serve, 'erhua', path=self.path, stop=stop.is_set, resolve=self.resolve,
                                 launch=launch, poll=collect, verify_late=lambda: [])
            try:
                self.assertTrue(waiting.wait(2))
                begin = time.monotonic()
                listen.on_report(self.db, [dp(SMOKE, 'alarm', state.now_ms())])
                self.assertTrue(alarm.wait(2))
                self.assertLess(times[0] - begin, 2)
            finally:
                stop.set()
                release.set()
            worker.result()

    def latest_drill(self, offset):
        with redirect_stdout(io.StringIO()) as output:
            self.admin('status', offset=offset)
        return json.loads(output.getvalue())['latest_drill']

    def test_unpressed_drill_cancelled_permanently_on_alarm(self):
        self.admin('drill', '--seconds', '60')
        self.push(dp(SMOKE, 'alarm', self.now + 1), offset=1)
        self.push(dp(SMOKE, 'normal', self.now + 2), offset=2)
        self.push(dp('checking_result', 'check_success', self.now + 3), offset=3)
        for role in state.PROFILES:
            self.assertIsNone(self.claim(role, 4))
        drill = self.latest_drill(4)
        self.assertEqual((drill['state'], drill['consumed'], drill['cancelled_at']), ('cancelled', None, self.now+1))

    def test_shadow_alarm_cancels_drill_before_or_after_press(self):
        for base, press in [(0, False), (100, True)]:
            self.push(dp(SMOKE, 'alarm', self.now+base+1), offset=base+1)
            self.deliver(self.claim(offset=base+2), base+2)
            self.push(dp(SMOKE, 'normal', self.now+base+3), offset=base+3)
            self.admin('drill', '--seconds', '900', offset=base+4)
            if press:
                self.push(dp('checking_result', 'check_success', self.now+base+5), offset=base+5)
            now = self.now+base+61_000
            self.assertIsNone(state.claim(self.db, 'erhua', now, verify_late=lambda: [dp(CO, 'alarm', now)]))
            self.push(dp(CO, 'normal', now+1), offset=base+61_001)
            if not press:
                self.assertEqual(self.latest_drill(base+61_002)['state'], 'cancelled')
            else:
                self.assertEqual({r['status'] for r in self.latest_drill(base+61_002)['routes'].values()}, {'suppressed'})
            # Use a new time range for the next case without reusing an older CO report.

    def test_future_push_and_shadow_do_not_poison_watermarks(self):
        future = self.now+1_000_000
        with self.assertLogs(level='WARNING') as logs:
            self.push(dp(CO, 'normal', future), dp(SMOKE, 'alarm', self.now+1), offset=1)
            self.assertEqual(self.deliver(self.claim(offset=2), 2), 'accepted')
            self.push(dp(SMOKE, 'normal', self.now+3), offset=3)
            job = state.claim(self.db, 'erhua', self.now+61_000,
                              verify_late=lambda: [dp(CO, 'normal', future)])
        self.assertIn('source=push', logs.output[0])
        self.assertIn('source=shadow', logs.output[1])
        self.assertIsNone(job)
        self.push(dp(CO, 'alarm', self.now+61_001), offset=61_001)
        self.assertEqual(self.claim(offset=61_002)['hazards'], 2)

    def test_late_receipt_already_covered_by_launched_recovery(self):
        self.push(dp(CO, 'alarm', self.now+1), offset=1)
        self.deliver(self.claim(offset=2), 2)
        self.push(dp(CO, 'normal', self.now+3), offset=3)
        self.push(dp(SMOKE, 'alarm', self.now+4), offset=4)
        second = dispatch.start(self.db, self.claim(offset=5), TEXT, self.resolve, Mock(), lambda: self.now+5)
        self.push(dp(SMOKE, 'normal', self.now+6), offset=6)
        self.assertIsNone(self.claim(offset=7))
        recovery = self.claim(offset=24005)
        self.assertEqual((recovery['incident'], recovery['latest_incident']), (1,2))
        self.deliver(recovery, 24006)
        dispatch.complete(self.db, second, lambda *_: ('accepted','later'), lambda: self.now+24007)
        self.assertIsNone(self.claim(offset=24008))

    def test_old_shadow_in_progress_does_not_delay_new_alarm(self):
        release, stop = threading.Event(), threading.Event()
        entered, sent, discarded = (threading.Event() for _ in range(3))
        launched = []
        def logged(msg, *args):
            if msg == 'discarded stale shadow profile=%s' and args[0] == 'erhua':
                discarded.set()
        self.now -= 65_000
        self.db.execute('UPDATE installation SET armed_at=?', (self.now,))
        self.db.execute('UPDATE mounts SET since=?,expires=?', (self.now, self.now+90_000))
        self.push(dp(SMOKE, 'alarm', self.now+1), offset=1)
        self.assertEqual(self.deliver(self.claim(offset=2), 2), 'accepted')
        self.assertTrue(self.create_ticket(2))
        self.push(dp(SMOKE, 'normal', self.now+3), offset=3)
        def verify():
            entered.set()
            self.assertTrue(release.wait(5))
            return [dp(CO, 'normal', state.now_ms())]
        def launch(profile, target, text):
            self.assertEqual(profile, 'erhua')
            self.assertIn('一氧化碳报警', text)
            self.assertFalse(release.is_set())
            launched.append(time.monotonic())
            sent.set()
        with patch.object(dispatch.logging, 'info', side_effect=logged), ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(dispatch.serve, 'erhua', path=self.path, stop=stop.is_set, resolve=self.resolve,
                                 launch=launch, poll=lambda *_: ('accepted','fixture'), verify_late=verify)
            try:
                self.assertTrue(entered.wait(2))
                begin = time.monotonic()
                listen.on_report(self.db, [dp(CO, 'alarm', state.now_ms())])
                self.assertTrue(self.create_ticket())
                self.assertEqual([(t['hazards'], t['phase']) for t in self.tickets()],
                                 [(1, 'created'), (2, 'created')])
                self.assertLess(time.monotonic() - begin, 2)
                self.assertTrue(sent.wait(2))
                self.assertLess(launched[0] - begin, 2)
                release.set()
                self.assertTrue(discarded.wait(2))
                self.assertEqual(self.db.execute("SELECT count(*) FROM deliveries WHERE kind='recovery'").fetchone()[0], 0)
            finally:
                stop.set()
                release.set()
            future.result()
        self.assertTrue(state.danger(self.db))

    def test_reclaim_only_versioned_unstarted_alarm_and_recovery(self):
        self.push(dp(SMOKE, 'alarm', self.now+1), offset=1)
        self.claim(offset=2)
        def restart(role, offset):
            with closing(state.connect(self.path)) as db, state.profile_fence(db, role, worker=True):
                state.reclaim(db, role, self.now+offset)
        for role in state.PROFILES:
            restart(role, 3)
        self.assertIsNone(self.claim('anan', 4))
        job = self.claim(offset=4)
        self.assertEqual((job['ordinal'], job['attempt']), (1,2))
        self.deliver(job, 5)
        self.push(dp(SMOKE, 'normal', self.now+6), offset=6)
        old = self.claim(offset=7)
        restart('erhua', 8)
        new = self.claim(offset=9)
        self.assertEqual((new['kind'], new['ordinal'], new['attempt']), ('recovery',4,2))
        self.assertEqual(self.deliver(old, 10), 'suppressed')
        self.assertEqual(self.deliver(new, 11), 'accepted')

    def test_pre_version_reservation_is_not_reclaimed(self):
        self.push(dp(SMOKE, 'alarm', self.now+1), offset=1)
        self.assertIsNotNone(self.claim(offset=2))
        self.db.execute("UPDATE deliveries SET claim_version=NULL WHERE profile='erhua'")
        with closing(state.connect(self.path)) as db, state.profile_fence(db, 'erhua', worker=True):
            state.reclaim(db, 'erhua', self.now + 3)
        self.assertIsNone(self.claim(offset=4))

    def test_external_entry_sees_intent_and_crash_survives_revocation(self):
        self.push(dp(CO, 'alarm', self.now+1), offset=1)
        job = self.claim(offset=2)
        def interrupt(*_):
            with closing(state.connect(self.path, readonly=True)) as other:
                row = other.execute('SELECT intent_at,launched_at,status FROM deliveries').fetchone()
                self.assertEqual(tuple(row), (self.now+3, None, 'unknown'))
            raise SystemExit('simulated interruption')
        with self.assertRaises(SystemExit):
            self.deliver(job, 3, interrupt)
        self.admin('revoke','erhua',offset=4)
        state.reclaim(self.db,'erhua',self.now+5)
        self.admin('grant','erhua',offset=6)
        self.assertIsNone(self.claim(offset=7))
        self.assertEqual(tuple(self.db.execute('SELECT status,completed_at FROM deliveries').fetchone()), ('unknown',None))

    def test_reminder_from_channel_call_not_reservation_and_redacted_logs(self):
        self.push(dp(CO, 'alarm', self.now+1), offset=1)
        first = self.claim(offset=2)
        with self.assertLogs(level='INFO') as logs:
            self.assertEqual(self.deliver(first, 10002), 'accepted')
        self.assertIsNone(self.claim(offset=30002))
        self.assertIsNone(self.claim(offset=40001))
        self.assertEqual(self.claim(offset=40002)['ordinal'], 2)
        joined = ' '.join(logs.output)
        self.assertIn('status=accepted', joined)
        self.assertIn('profile=erhua', joined)
        for private in [self.targets['erhua'], '紧急撤离', 'platform-fixture']:
            self.assertNotIn(private, joined)

    def test_fresh_co_bypasses_failed_smoke_backoff(self):
        self.push(dp(SMOKE, 'alarm', self.now+1), offset=1)
        self.assertEqual(self.deliver(self.claim(offset=2), 3, Mock(side_effect=dispatch.LaunchFailure())), 'failed')
        self.assertIsNone(self.claim(offset=4))
        self.push(dp(CO, 'alarm', self.now+5), offset=5)
        job = self.claim(offset=6)
        self.assertIsNotNone(job)
        self.assertEqual(job['hazards'], 3)
        self.assertEqual(self.deliver(job, 7), 'accepted')

    def test_failed_start_never_marks_launch_and_collection_uses_absolute_deadline(self):
        self.push(dp(SMOKE, 'alarm', self.now+1), offset=1)
        job = self.claim(offset=2)
        self.assertEqual(self.deliver(job, 3, Mock(side_effect=dispatch.LaunchFailure())), 'failed')
        self.assertEqual(tuple(self.db.execute('SELECT intent_at,launched_at,status FROM deliveries').fetchone()),
                         (self.now+3,None,'failed'))
        child = MagicMock(returncode=0)
        child.communicate.return_value = (b'{}', None)
        with patch.object(dispatch.time, 'monotonic', return_value=22):
            dispatch._collect(child, 'erhua', self.targets['erhua'], deadline=24)
        child.communicate.assert_called_once_with(timeout=2)

    def test_batch_transient_danger_is_order_independent(self):
        for idx, reverse in enumerate((False, True)):
            base = 10 * idx
            self.admin('drill', '--seconds', '2', offset=base)
            points = [dp(CO, 'alarm', self.now+base+5), dp(CO, 'normal', self.now+base+6),
                      dp('checking_result', 'check_success', self.now+base+6)]
            self.push(*(reversed(points) if reverse else points), offset=base+6)
            self.assertEqual(self.latest_drill(base+6)['state'], 'cancelled')
            self.assertFalse(state.danger(self.db))
            self.assertIsNone(self.claim(offset=base+6))

    def test_new_hazard_has_own_freshness_and_both_channels_launch(self):
        self.now -= 96_000
        self.db.execute('UPDATE installation SET armed_at=?', (self.now,))
        self.db.execute('UPDATE mounts SET since=?,expires=?', (self.now,self.now+200_000))
        def resolve(profile, now):
            return profile+'-verified', self.now+200_000, self.targets[profile]
        self.push(dp(SMOKE, 'alarm', self.now+1), offset=1)
        self.assertEqual(self.deliver(self.claim(offset=1), 1), 'accepted')
        self.assertTrue(self.create_ticket(1, resolve=resolve))
        # Fresh smoke must not freshen a delayed CO escalation. Only CO mints a new ticket.
        self.push(dp(CO, 'alarm', self.now+2), dp(SMOKE, 'alarm', self.now+96_000), offset=96_000)
        self.assertTrue(state.plan(self.db, 'erhua', self.now+96_000)['late'])
        self.push(dp(CO, 'alarm', self.now+96_001), offset=96_001)
        self.assertEqual([(t['hazards'], t['reported_at']) for t in self.tickets()],
                         [(1, self.now + 1), (2, self.now + 2)])
        stop, arrivals = threading.Event(), queue.Queue()
        def launch(profile, _, text):
            arrivals.put((profile, text, time.monotonic()))
        queries = []
        before = time.monotonic()
        with ThreadPoolExecutor(1) as pool:
            worker = pool.submit(dispatch.serve, 'erhua', path=self.path, stop=stop.is_set, resolve=resolve,
                                 launch=launch, poll=lambda *_: ('accepted','ok'), verify_late=lambda: queries.append(1))
            try:
                self.assertTrue(self.create_ticket(96_002, resolve=resolve))
                ticket = self.tickets()[-1]
                self.assertEqual(ticket['phase'], 'created')
                self.assertIn('一氧化碳报警', anan_once.content(ticket, TEXT))
                self.assertLess(time.monotonic() - before, 2)
                profile, text, started = arrivals.get(timeout=2)
                self.assertEqual(profile, 'erhua')
                self.assertIn('烟雾和一氧化碳报警', text)
                self.assertNotIn('同时报警', text)
                self.assertIn('第 2/3', text)
                self.assertLess(started - before, 2)
            finally:
                stop.set()
            worker.result()
        self.assertEqual(queries, [])

    def test_delayed_recovery_requires_both_readings_and_final_kind_admission(self):
        self.push(dp(SMOKE, 'alarm', self.now+1), offset=1)
        self.deliver(self.claim(offset=2), 2)
        now = self.now+65_000
        # Delayed reminder becomes recovery. Incomplete proof survives replanning.
        now += 30_000
        self.db.execute('UPDATE mounts SET expires=?', (now+90_000,))
        plan = state.plan(self.db, 'erhua', now)
        self.assertEqual(plan['kind'], 'alarm')
        self.assertIsNone(state.reserve(self.db,'erhua',plan,now,snapshot=[dp(SMOKE,'normal',now)]))
        for points in ([], [dp(CO,'normal',now)], [dp(CO,'normal',now),dp(SMOKE,'normal',now+1)]):
            self.assertIsNone(state.claim(self.db,'erhua',now,verify_late=lambda:points))
        both = [dp(c,'normal',now) for c in state.SIGNALS]
        kinds = []
        self.assertIsNone(state.reserve(self.db,'erhua',state.plan(self.db,'erhua',now),now,snapshot=both,
                                        admit=lambda k: kinds.append(k) or k=='alarm'))
        self.assertEqual(kinds,['recovery'])
        self.assertEqual(state.claim(self.db,'erhua',now,verify_late=lambda:both)['kind'],'recovery')

    def test_shadow_replan_checks_final_job_admission(self):
        self.push(dp(CO,'alarm',self.now+1),offset=1)
        self.deliver(self.claim(offset=2),2)
        at = self.now+95_000
        self.db.execute('UPDATE mounts SET expires=?',(at+90_000,))
        candidate = state.plan(self.db,'erhua',at)
        self.assertEqual((candidate['kind'], candidate['late']),('alarm',True))
        kinds = []
        result = state.reserve(self.db,'erhua',candidate,at,snapshot=[dp(c,'normal',at) for c in state.SIGNALS],
                               admit=lambda kind:kinds.append(kind) or kind=='alarm')
        self.assertIsNone(result)
        self.assertEqual(kinds,['recovery'])
        self.assertEqual(self.db.execute("SELECT count(*) FROM deliveries WHERE kind='recovery'").fetchone()[0],0)

    def test_shadow_timeout_backs_off_and_new_danger_bypasses_it(self):
        self.now -= 65_000
        self.db.execute('UPDATE installation SET armed_at=?',(self.now,))
        self.db.execute('UPDATE mounts SET since=?,expires=?',(self.now,self.now+90_000))
        self.push(dp(CO,'alarm',self.now+1),offset=1)
        self.deliver(self.claim(offset=2),2)
        self.push(dp(CO,'normal',self.now+3),offset=3)
        queries, attempts = [], []
        checked, stop, sent = (threading.Event() for _ in range(3))
        def fail():
            queries.append(1)
            raise TimeoutError('simulated')
        def heartbeat():
            if queries:
                attempts.append(1)
                if len(attempts)>=8:
                    checked.set()
            return stop.is_set()
        def launch(profile,target,text):
            self.assertIn('紧急撤离',text)
            sent.set()
        with ThreadPoolExecutor(1) as pool:
            worker = pool.submit(dispatch.serve,'erhua',path=self.path,stop=heartbeat,resolve=self.resolve,
                                 launch=launch,poll=lambda *_:('accepted','ok'),verify_late=fail)
            try:
                self.assertTrue(checked.wait(2))
                self.assertEqual(len(queries),1)
                self.assertEqual(self.db.execute("SELECT count(*) FROM deliveries WHERE kind='recovery'").fetchone()[0],0)
                listen.on_report(self.db,[dp(SMOKE,'alarm',state.now_ms())])
                self.assertTrue(sent.wait(2))
            finally:
                stop.set()
            worker.result()

    def test_five_rounds_launch_while_four_real_simulated_processes_wait(self):
        stop, called = threading.Event(), queue.Queue()
        children = []
        def launch(profile, target, text):
            # A real local process with its output pipe open exercises the production observer.
            child = subprocess.Popen([sys.executable,'-c','import sys;sys.stdin.read()'],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            children.append(child)
            called.put((text,time.monotonic()))
            return child
        with ThreadPoolExecutor(1) as pool:
            worker = pool.submit(dispatch.serve,'erhua',path=self.path,stop=stop.is_set,resolve=self.resolve,launch=launch)
            try:
                for n in range(5):
                    begin = time.monotonic()
                    listen.on_report(self.db,[dp(CO,'alarm',state.now_ms())])
                    text, stamp = called.get(timeout=2)
                    self.assertIn('第 1/3',text)
                    self.assertLess(stamp-begin,2)
                    self.assertTrue(all(child.poll() is None for child in children))
                    if n == 4:
                        print('simulated fifth round with four open receipt pipes (ms):', round(1000*(stamp-begin),3))
                    listen.on_report(self.db,[dp(CO,'normal',state.now_ms())])
            finally:
                stop.set()
                for child in children:
                    child.stdin.close()
            worker.result()
        self.assertEqual(self.db.execute("SELECT count(*) FROM deliveries WHERE status='unknown' AND completed_at IS NOT NULL").fetchone()[0],5)

    def test_one_receipt_write_failure_preserves_intent_and_worker_continues(self):
        self.db.execute("""CREATE TRIGGER fail_receipt BEFORE UPDATE OF status ON deliveries
                           WHEN new.status='accepted' AND old.incident=1 BEGIN SELECT RAISE(FAIL,'private fixture'); END""")
        stop, calls, error = threading.Event(), queue.Queue(), threading.Event()
        resume, failures = threading.Event(), []
        def log(job, status, when):
            if status.startswith('receipt-error/'):
                failures.append((job['incident'], status))
                error.set()
                # Keep the first local retry out of the listener's write transaction.
                # The dispatch loop must still be able to launch the next alarm.
                if not resume.wait(2):
                    failures.append((job['incident'], 'retry barrier timed out'))
        with patch.object(dispatch,'audit',side_effect=log), ThreadPoolExecutor(1) as pool:
            worker = pool.submit(dispatch.serve,'erhua',path=self.path,stop=stop.is_set,resolve=self.resolve,
                                 launch=lambda *args:calls.put(args),poll=lambda *_:('accepted','ok'))
            try:
                listen.on_report(self.db,[dp(CO,'alarm',state.now_ms())])
                self.assertIn('一氧化碳报警',calls.get(timeout=2)[2])
                self.assertTrue(error.wait(2))
                first = self.db.execute("SELECT status,intent_at,completed_at FROM deliveries WHERE incident=1").fetchone()
                self.assertEqual((first['status'], first['completed_at']), ('unknown', None))
                self.assertIsNotNone(first['intent_at'])
                self.db.execute('DROP TRIGGER fail_receipt')
                listen.on_report(self.db,[dp(CO,'normal',state.now_ms())])
                listen.on_report(self.db,[dp(SMOKE,'alarm',state.now_ms())])
                self.assertIn('烟雾报警',calls.get(timeout=2)[2])
            finally:
                stop.set()
                resume.set()
            worker.result()
        self.assertEqual(failures, [(1, 'receipt-error/IntegrityError')])
        self.assertTrue(calls.empty())
        self.assertEqual([tuple(r) for r in self.db.execute('SELECT incident,status FROM deliveries ORDER BY incident')],
                         [(1,'accepted'),(2,'accepted')])

    def test_serve_reclaims_only_unstarted_under_exclusive_worker_lock(self):
        self.push(dp(CO,'alarm',self.now+1),offset=1)
        self.claim(offset=2)
        entered, release, stop = threading.Event(), threading.Event(), threading.Event()
        sent = []
        def resolve(role, now):
            entered.set()
            self.assertTrue(release.wait(2))
            return self.resolve(role,now)
        def launch(*args):
            sent.append(args[2]); stop.set()
        def serve():
            dispatch.serve('erhua',path=self.path,stop=stop.is_set,resolve=resolve,launch=launch,poll=lambda *_:('accepted','ok'))
        with ThreadPoolExecutor(1) as pool:
            first = pool.submit(serve)
            try:
                self.assertTrue(entered.wait(2))
                with self.assertRaises(BlockingIOError):
                    serve()
                self.assertEqual(tuple(self.db.execute('SELECT attempt,status,intent_at FROM deliveries').fetchone()),(2,'reserved',None))
            finally:
                release.set(); stop.set()
            first.result()
        self.assertEqual(len(sent),1)
        listen.on_report(self.db,[dp(CO,'normal',state.now_ms())])
        self.assertEqual(self.claim()['kind'],'recovery')
        stop.clear(); serve()
        self.assertEqual(len(sent),2)
        self.assertIn('设备状态更新',sent[-1])
        listen.on_report(self.db,[dp(CO,'alarm',state.now_ms())])
        job = self.claim()
        def crash(*_):
            raise SystemExit()
        with self.assertRaises(SystemExit):
            self.deliver(job,100,crash)
        loops = iter([False,False,True])
        dispatch.serve('erhua',path=self.path,stop=lambda:next(loops),resolve=resolve,launch=launch)
        self.assertEqual(len(sent),2)
        self.assertEqual(self.db.execute('SELECT status FROM deliveries WHERE incident=2').fetchone()[0],'unknown')

    def test_readonly_expired_drill_and_binding_loss_cancels_unstarted_siblings(self):
        self.admin('drill','--seconds','1')
        self.push(dp('checking_result','check_success',self.now+1),offset=1)
        self.assertEqual({r['status'] for r in self.latest_drill(1000)['routes'].values()},{'expired'})
        self.assertEqual(self.db.execute('SELECT DISTINCT status FROM drill_routes').fetchone()[0],'ready')
        self.admin('drill','--seconds','2',offset=2)
        self.push(dp('checking_result','check_success',self.now+3),offset=3)
        job = self.claim(offset=4)
        self.assertEqual(dispatch.deliver(self.db,job,TEXT,resolve=Mock(side_effect=binding.Unavailable()),clock=lambda:self.now+4),'unavailable')
        self.assertEqual(self.latest_drill(4)['routes']['erhua']['status'],'suppressed')
        self.assertNotIn('anan', self.latest_drill(4)['routes'])
        self.assertEqual([(r['phase'], r['reported_at']) for r in self.tickets()],
                         [('ready', self.now + 1), ('ready', self.now + 3)])
        with patch.object(dispatch,'audit') as audit:
            self.assertEqual(self.deliver(job,5),'suppressed')
            audit.assert_not_called()

    def test_contradictory_receipt_identifiers_fail_closed(self):
        data = {'isSendSuccess':1,'msgServerId':'1234'}
        for fields, inner in [({'profile':'anan'},{}),({'platform':'wecom'},{}),({'chat_id':'wrong'},{}),({}, {'chatId':'wrong'}),({}, {'toId':'wrong'})]:
            reply = dict(success=True,raw_response={'code':0,'data':dict(data,**inner)},**fields)
            self.assertEqual(dispatch._receipt('erhua',self.targets['erhua'],json.dumps(reply),0)[0],'unknown')

    def test_full_slots_then_batch_clear_and_reopen(self):
        self.db.execute('UPDATE mounts SET expires=?', (self.now + 300_000,))
        for i, new_code in enumerate((SMOKE, CO)):
            base = i * 70_000
            self.push(dp(SMOKE, 'alarm', self.now+base+1), offset=base+1)
            for delay in (1, 30001, 60001):
                job = self.claim(offset=base+delay)
                self.assertEqual(job['ordinal'], 1+delay//30000)
                outcome = dispatch.deliver(self.db, job, TEXT, resolve=lambda p,n:(p+'-verified', self.now+300_000,self.targets[p]),
                                           launch=Mock(), collect=lambda *_:('accepted','123'), clock=lambda:self.now+base+delay)
                self.assertEqual(outcome, 'accepted')
                self.assertEqual(len(self.tickets()), i*2+1)
            clear, reopen = base+60002, base+60003
            packet = [dp(new_code,'alarm',self.now+reopen),dp(SMOKE,'normal',self.now+clear),
                      dp(new_code,'normal',self.now+reopen),dp(new_code,'alarm',self.now+reopen)]
            self.push(*packet, offset=reopen)
            self.push(*reversed(packet), offset=reopen)
            job = self.claim(offset=reopen)
            self.assertEqual((job['ordinal'], job['hazards'],job['kind']), (1,state.SIGNALS[new_code],'alarm'))
            self.assertEqual(len(self.tickets()), i*2+2)
            self.assertEqual(self.tickets()[-1]['hazards'], state.SIGNALS[new_code])
            self.push(dp(new_code,'normal',self.now+reopen+1),offset=reopen+1)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM incidents').fetchone()[0],4)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM deliveries WHERE kind='recovery'").fetchone()[0],0)

    def test_recovery_must_still_be_recent_at_intent(self):
        self.push(dp(CO,'alarm',self.now+1),offset=1)
        self.deliver(self.claim(offset=1),1)
        self.push(dp(CO,'normal',self.now+2),offset=2)
        recovery = self.claim(offset=3)
        launch = Mock()
        self.assertEqual(self.deliver(recovery,65000,launch),'suppressed')
        launch.assert_not_called()
        both = [dp(c,'normal',self.now+2) for c in state.SIGNALS]
        self.assertIsNone(self.claim(offset=65001))
        checked = state.claim(self.db,'erhua',self.now+65002,verify_late=lambda:both)
        self.assertEqual(self.deliver(checked,65003,launch),'accepted')
        launch.assert_called_once()

    def test_recovery_waits_for_earlier_warning_only_in_same_generation(self):
        self.push(dp(CO,'alarm',self.now+1),offset=1)
        earlier = dispatch.start(self.db,self.claim(offset=2),TEXT,self.resolve,Mock(),lambda:self.now+2)
        self.push(dp(CO,'normal',self.now+3),dp(SMOKE,'alarm',self.now+4),offset=4)
        self.deliver(self.claim(offset=4),4)
        self.push(dp(SMOKE,'normal',self.now+5),offset=5)
        self.assertIsNone(self.claim(offset=6))
        dispatch.complete(self.db,earlier,lambda *_:('accepted','123'),lambda:self.now+7)
        self.assertEqual([row['phase'] for row in self.tickets()], ['ready', 'ready'])
        self.assertEqual(self.claim(offset=8)['kind'],'recovery')  # Pending Anan jobs are independent.

    def test_future_check_does_not_reserve_its_dedup_key(self):
        self.admin('drill','--seconds','2')
        check = dp('checking_result','check_success',self.now+10)
        with self.assertLogs(level='WARNING'):
            self.push(check,offset=1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM self_checks').fetchone()[0],0)
        self.push(check,offset=10)
        self.assertEqual(self.claim(offset=11)['kind'],'drill')

    def test_qiwe_alarm_requires_consistent_cli_and_server_evidence(self):
        target = self.targets["erhua"]
        data = {"isSendSuccess": 1, "msgServerId": "123"}
        raw = {"code": 0, "data": [data]}
        reply = {"success": True, "raw_response": raw}
        self.assertEqual(dispatch._receipt("erhua", target, bytearray(json.dumps(reply).encode()), 0),
                         ("accepted", "123"))
        self.assertEqual(dispatch._receipt("erhua", target, json.dumps(reply), 1)[0], "unknown")
        for changed in ({**reply, "skipped": True}, {**reply, "duplicate": True},
                        {**reply, "msgServerId": "999"}, {**reply, "message_id": "999"},
                        {**reply, "msgUniqueIdentifier": "not-verified"},
                        {**reply, "raw_response": {**raw, "data": [{**data, "roomId": "wrong"}]}},
                        {**reply, "raw_response": {**raw, "data": [{"isSendSuccess": 1}]}}):
            self.assertEqual(dispatch._receipt("erhua", target, json.dumps(changed), 0)[0], "unknown")
        duplicate = json.dumps(reply).replace('"code": 0', '"code": 1, "code": 0')
        self.assertEqual(dispatch._receipt("erhua", target, duplicate, 0)[0], "unknown")


    def test_qiwe_ambiguous_receipt_survives_restart_without_replaying(self):
        self.push(dp(CO, "alarm", self.now + 1), offset=2)
        job = self.claim("erhua", 3)
        child = MagicMock(returncode=0)
        child.communicate.return_value = (json.dumps({
            "success": True, "raw_response": {"code": 0, "data": {"msgServerId": 123}}}).encode(), b"")
        launch = Mock(return_value=child)
        self.assertEqual(dispatch.deliver(self.db, job, TEXT, resolve=self.resolve, launch=launch,
                                         clock=lambda: self.now + 4), "unknown")
        with closing(state.connect(self.path)) as reopened:
            self.assertIsNone(state.claim(reopened, "erhua", self.now + 5))
            self.assertIsNone(state.claim(reopened, "anan", self.now + 5))
            self.assertEqual(reopened.execute("SELECT COUNT(*) FROM anan_once").fetchone()[0], 1)
            row = reopened.execute("SELECT status, retry_at FROM deliveries WHERE profile='erhua'").fetchone()
            self.assertEqual(tuple(row), ("unknown", None))
        launch.assert_called_once()

    def test_receipt_rejects_wrong_protocol_types(self):
        for field, invalid in [('code', [False,0.0]), ('isSendSuccess',[True,1.0,'1']),
                               ('msgServerId',[True,{},[42],-1,0,'-4','private text',1.5])]:
            for value in invalid:
                data = {'isSendSuccess':1,'msgServerId':'42'}
                raw = {'code':0,'data':data}
                (raw if field=='code' else data)[field] = value
                self.assertEqual(dispatch._receipt('erhua',self.targets['erhua'],json.dumps(dict(success=True, raw_response=raw)),0),
                                 ('unknown','receipt-mismatch'))
        for value in (False,{},['123'],'arbitrary text'):
            reply = dict(success=True,platform='wecom',chat_id='work-fixture',message_id=value)
            self.assertEqual(dispatch._receipt('anan',self.targets['anan'],json.dumps(reply),0)[0],'unknown')

    def test_worker_drill_restart_before_after_intent_and_expiry(self):
        self.admin('drill','--seconds','10')
        self.push(dp('checking_result','check_success',self.now+1),offset=1)
        self.claim(offset=2)
        with self.assertRaises(SystemExit):
            self.create_ticket(3, launch=Mock(side_effect=SystemExit()))
        with closing(state.connect(self.path)) as reopened:
            state.initialize(reopened, self.now + 4)
            self.assertFalse(self.create_ticket(4, db=reopened))
        ticket, = self.tickets()
        self.assertEqual(ticket['phase'], 'creating')
        self.assertIsNone(ticket['released_at'])
        launch = Mock()
        def run(role):
            loops = iter([False, False, True])
            dispatch.serve(role,path=self.path,stop=lambda:next(loops),resolve=self.resolve,
                           launch=launch,poll=lambda *_:('accepted','4512'))
        run('erhua')
        run('erhua')
        launch.assert_called_once()
        routes = self.latest_drill(5)['routes']
        self.assertEqual((routes['erhua']['attempt'],routes['erhua']['generation'],routes['erhua']['message_id']), (2,2,'4512'))
        self.assertNotIn('anan', routes)
        self.assertIsNone(ticket['job_id'])
        self.admin('drill','--seconds','1',offset=6)
        self.push(dp('checking_result','check_success',self.now+7),offset=7)
        self.claim(offset=8)
        with patch.object(state,'now_ms',return_value=self.now+2000):
            run('erhua')
        launch.assert_called_once()

    def test_worker_collects_split_receipt_despite_launch_record_failure(self):
        self.db.execute("""CREATE TRIGGER fail_stamp BEFORE UPDATE OF launched_at ON deliveries
            WHEN new.launched_at IS NOT NULL BEGIN SELECT RAISE(FAIL,'fixture'); END""")
        children, calls, stop = [], queue.Queue(), threading.Event()
        def launch(role, target, text):
            reply = json.dumps({'success':True,'raw_response':{'code':0,'data':{'isSendSuccess':1,'msgServerId':'95273412','toId':target[5:]}}})
            script = f"import os,time;os.write(1,{reply[:30].encode()!r});time.sleep(.08);os.write(1,{reply[30:].encode()!r})"
            child = subprocess.Popen([sys.executable,'-c',script], stdout=subprocess.PIPE)
            children.append(child); calls.put(text)
            return child
        def saved(kind):
            return self.db.execute('SELECT receipt,intent_at,launched_at FROM deliveries WHERE kind=? AND status=?', (kind,'accepted')).fetchone()
        with ThreadPoolExecutor(1) as pool:
            worker = pool.submit(dispatch.serve,'erhua',path=self.path,stop=stop.is_set,resolve=self.resolve,launch=launch)
            try:
                for value, kind in [('alarm','alarm'),('normal','recovery')]:
                    listen.on_report(self.db,[dp(CO,value,state.now_ms())]); calls.get(timeout=2)
                    end = time.monotonic()+2
                    while saved(kind) is None and time.monotonic()<end:
                        time.sleep(.01)
                    row = saved(kind)
                    self.assertIsNotNone(row)
                    self.assertEqual((row['receipt'], row['launched_at']),('95273412',None))
                    self.assertIsNotNone(row['intent_at'])
            finally:
                stop.set()
            worker.result()
        self.assertEqual(len(children),2)
        self.assertTrue(all(c.returncode==0 and c.stdout.closed for c in children))

    def test_live_child_pipe_error_is_reaped_before_another_alarm(self):
        children = []
        stop, calls = threading.Event(), queue.Queue()
        def launch(*_):
            child = subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)'],stdout=subprocess.PIPE)
            children.append(child)
            # Invalidate the actual read handle while the simulated sender is alive.
            child.stdout.close()
            calls.put(child)
            return child
        with ThreadPoolExecutor(1) as pool:
            worker = pool.submit(dispatch.serve,'erhua',path=self.path,stop=stop.is_set,resolve=self.resolve,launch=launch)
            try:
                for n in (1,2):
                    listen.on_report(self.db,[dp(CO,'alarm',state.now_ms())]); child = calls.get(timeout=2)
                    end = time.monotonic()+2
                    while time.monotonic()<end:
                        row = self.db.execute('SELECT status,receipt FROM deliveries WHERE incident=? AND completed_at IS NOT NULL',(n,)).fetchone()
                        if row is not None:
                            break
                        time.sleep(.01)
                    self.assertIsNotNone(row)
                    self.assertEqual(tuple(row),('unknown','ValueError'))
                    self.assertIsNotNone(child.returncode)
                    listen.on_report(self.db,[dp(CO,'normal',state.now_ms())])
            finally:
                stop.set()
            worker.result()
        self.assertEqual(len(children),2)

    def test_exited_child_after_deadline_harvests_only_bounded_output(self):
        for oversized in (False,True):
            reply = json.dumps(dict(success=True,raw_response={'code':0,'data':{'isSendSuccess':1,'msgServerId':987}})).encode()
            child = subprocess.Popen([sys.executable,'-c',f'import os;os.write(1,{reply!r})'], stdout=subprocess.PIPE)
            with child, patch.object(dispatch,'MAX_OUTPUT',10 if oversized else 1024):
                child.wait(timeout=2)
                result = dispatch.poll_channel(child,'erhua',self.targets['erhua'],time.monotonic()-1,bytearray())
                self.assertEqual(result, ('unknown','receipt-too-large') if oversized else ('accepted','987'))

    def test_persistent_write_failure_exhausts_local_retries_without_resend(self):
        self.push(dp(CO,'alarm',self.now+1),offset=1)
        self.db.execute("""CREATE TRIGGER refuse BEFORE UPDATE OF status ON deliveries WHEN new.status='accepted'
                            BEGIN SELECT RAISE(FAIL,'fixture'); END""")
        launch = Mock(); loops = iter([False, False, True])
        with self.assertLogs(level='INFO') as log:
            dispatch.serve('erhua',path=self.path,stop=lambda:next(loops),resolve=self.resolve,
                           launch=launch,poll=lambda *_:('accepted','123'))
        self.assertEqual(sum('receipt-error/IntegrityError' in m for m in log.output),1+len(dispatch.WRITE_DELAYS))
        launch.assert_called_once()
        self.assertEqual(tuple(self.db.execute('SELECT status,completed_at FROM deliveries').fetchone()),('unknown',None))

    def test_shadow_uses_query_completion_not_later_reservation(self):
        n = self.now
        self.push(dp(SMOKE, 'alarm', n+1), offset=1)
        candidate = state.plan(self.db, 'erhua', n+62_000)
        self.assertTrue(candidate['late'])
        points = [dp(CO, 'alarm', n+62_100), dp(SMOKE, 'normal', n+62_100),
                  dp(CO, 'normal', n+61_000)]
        with self.assertLogs(level='WARNING') as logs:
            job = state.reserve(self.db, 'erhua', candidate, n+63_000, points, checked_at=n+62_000)
        self.assertEqual(len(logs.records), 2)
        self.assertEqual((job['hazards'], job['checked_at']), (1, n+62_000))
        self.assertFalse(self.db.execute('SELECT 1 FROM shadow_alarms').fetchone())
        self.assertEqual(dict(self.db.execute('SELECT code,value FROM signals')), {SMOKE:'alarm', CO:'normal'})
        self.push(dp(SMOKE, 'normal', n+62_050), offset=63_001)
        self.assertFalse(state.danger(self.db))

    def test_reserved_warning_ages_during_proof_then_shadow_clears_it(self):
        self.push(dp(SMOKE, 'alarm', self.now+1), offset=1)
        launch = Mock()
        job = self.claim(offset=2)
        self.assertEqual(self.deliver(job, 65_002, launch), 'suppressed')
        launch.assert_not_called()
        check = Mock(return_value=[dp(SMOKE, 'normal', self.now+64_000)])
        self.assertIsNone(state.claim(self.db, 'erhua', self.now+65_003, verify_late=check))
        check.assert_called_once()
        self.assertFalse(state.danger(self.db))

    def check_aged_warning(self, snapshot):
        self.push(dp(SMOKE, 'alarm', self.now+1), offset=1)
        launch = Mock()
        self.assertEqual(self.deliver(self.claim(offset=2), 65_002, launch), 'suppressed')
        check = Mock(return_value=snapshot)
        job = state.claim(self.db, 'erhua', self.now+65_003, verify_late=check)
        self.assertEqual((job['ordinal'], job['checked_at']), (1, self.now+65_003))
        self.assertEqual(self.deliver(job, 65_004, launch), 'accepted')
        self.assertIsNone(self.claim(offset=65_005))
        check.assert_called_once()
        launch.assert_called_once()
        self.assertEqual([t['reported_at'] for t in self.tickets()], [self.now + 1])

    def test_reserved_warning_ages_then_conservative_recheck_launches_once(self):
        self.check_aged_warning([])

    def test_reserved_warning_rechecks_active_shadow_without_a_second_ticket(self):
        self.check_aged_warning([dp(SMOKE, 'alarm', self.now+62_000)])

    def test_regrant_requires_transition_then_reactivation_advances_remaining_slots(self):
        n = self.now
        self.push(dp(SMOKE, 'alarm', n+1), offset=2)
        self.assertEqual(self.deliver(self.claim(offset=3), 4), 'accepted')
        self.admin('revoke', 'erhua', offset=5)
        self.admin('grant', 'erhua', offset=6)
        self.push(dp(SMOKE, 'alarm', n+7), offset=8)
        self.assertIsNone(self.claim(offset=10))
        self.assertIsNone(self.claim(offset=45_000))
        self.push(dp(CO, 'alarm', n+11), offset=12)
        second = self.claim(offset=13)
        self.assertEqual((second['ordinal'], second['hazards'],second['received_at']), (2,3,n+12))
        self.assertEqual(self.deliver(second, 14), 'accepted')
        self.push(dp(CO,'normal',n+15), offset=16)
        self.assertIsNone(self.claim(offset=16))
        self.push(dp(CO,'alarm',n+17), offset=18)
        third = self.claim(offset=19)
        self.assertEqual((third['ordinal'], third['hazards'],third['received_at']), (3,3,n+18))
        self.assertGreater(third['push_id'], second['push_id'])
        self.assertEqual(self.deliver(third, 20), 'accepted')
        self.push(dp(CO,'normal',n+21),dp(CO,'alarm',n+22),offset=23)
        self.assertIsNone(self.claim(offset=24))

    def test_old_unaffected_normal_corroborates_delayed_recovery(self):
        n = self.now
        self.push(dp(SMOKE, 'alarm', n+1), offset=1)
        self.assertEqual(self.deliver(self.claim(offset=2),3), 'accepted')
        self.push(dp(SMOKE, 'normal', n+4), offset=4)
        candidate = state.plan(self.db, 'erhua', n+65_000)
        ok = dp(SMOKE, 'normal', n+4)
        for bad in ([], [dp(CO, 'normal', n+65_001)], [dp(CO, 'alarm', n-100)]):
            self.assertIsNone(state.reserve(self.db,'erhua',candidate,n+65_000,[ok,*bad]))
        job = state.reserve(self.db,'erhua',candidate,n+65_000,[ok, dp(CO,'normal',n-100)])
        self.assertEqual(self.deliver(job,65_001),'accepted')

    def test_latest_incident_exposes_per_push_times_and_only_valid_message_ids(self):
        n = self.now
        def send(profile, offset, result):
            job = self.claim(profile, offset)
            dispatch.deliver(self.db,job,TEXT,resolve=self.resolve,launch=Mock(),
                             clock=lambda:n+offset,collect=lambda *_:result)
        self.push(dp(SMOKE,'alarm',n+1), offset=5)
        send('erhua',6,('accepted','123'))
        child = MagicMock(returncode=1)
        child.communicate.return_value = (b'private diagnostic', None)
        self.assertTrue(self.create_ticket(7, launch=Mock(return_value=child)))
        self.push(dp(CO,'alarm',n+8), offset=12)
        send('erhua',13,('accepted','456'))
        self.push(dp(CO,'normal',n+14),dp(SMOKE,'normal',n+14),offset=18)
        send('erhua',19,('accepted','789'))
        with redirect_stdout(io.StringIO()) as out:
            self.admin('status', offset=20)
        text = out.getvalue()
        for private in ('receipt"',self.targets['erhua'],self.targets['anan'],'private diagnostic','erhua-verified'):
            self.assertNotIn(private,text)
        routes = json.loads(text)['latest_incident']['routes']
        self.assertEqual(set(routes),set(state.PROFILES))
        self.assertEqual([(r['kind'],r['reported_at']-n,r['received_at']-n,r['launched_at']-n,r['message_id'])
                          for r in routes['erhua']], [('alarm',1,5,6,'123'),('alarm',8,12,13,'456'),('recovery',14,18,19,'789')])
        self.assertEqual(len({r['push_id'] for r in routes['erhua']}),3)
        self.assertEqual(routes['anan'], [])
        rows = json.loads(text)['anan_once']
        self.assertEqual([(r['phase'], r['hazards']) for r in rows], [('ready', 2), ('unknown', 1)])
        self.assertNotIn('message_id', rows[1])
        self.assertNotIn('token', rows[1])
        self.assertNotIn(self.tickets()[0]['token'], text)
        self.push(dp(CO,'alarm',n+21),offset=23)
        with redirect_stdout(io.StringIO()) as out:
            self.admin('status',offset=24)
        self.assertEqual(json.loads(out.getvalue())['latest_incident']['routes'],{'anan':[], 'erhua':[]})

    def test_observer_connection_failure_never_announces_ready_or_reserves(self):
        self.push(dp(SMOKE, 'alarm', self.now+1),offset=2)
        launch = Mock()
        connect = state.connect
        def fail_observer(path):
            if threading.current_thread() is not threading.main_thread():
                raise state.sqlite3.OperationalError('simulated')
            return connect(path)
        with patch.object(state,'connect',side_effect=fail_observer), patch.object(dispatch.logging,'info') as log:
            with self.assertRaisesRegex(RuntimeError,'observer unavailable'):
                dispatch.serve('erhua',path=self.path,resolve=self.resolve,launch=launch)
            self.assertFalse(any('ready profile' in str(call) for call in log.call_args_list))
        launch.assert_not_called()
        self.assertEqual(self.db.execute('SELECT count(*) FROM deliveries').fetchone()[0],0)

    def test_observer_death_reaps_owned_process_without_replaying_intent(self):
        self.push(dp(SMOKE,'alarm',self.now+1),offset=2)
        children = []
        def launch(*_):
            child = subprocess.Popen([sys.executable,'-c','import time;time.sleep(5)'],stdout=subprocess.PIPE)
            children.append(child)
            return child
        with patch.object(dispatch.Observation,'advance',side_effect=RuntimeError('simulated')):
            with self.assertRaisesRegex(RuntimeError,'observer unavailable'):
                dispatch.serve('erhua',path=self.path,resolve=self.resolve,launch=launch)
        self.assertEqual(len(children),1)
        self.assertIsNotNone(children[0].returncode)
        self.assertTrue(children[0].stdout.closed)
        row = self.db.execute('SELECT status,intent_at,completed_at FROM deliveries').fetchone()
        self.assertEqual(row['status'],'unknown')
        self.assertIsNotNone(row['intent_at'])
        self.assertIsNone(row['completed_at'])
        self.assertIsNone(self.claim(offset=15))
        self.assertTrue(self.create_ticket(16))
        self.assertEqual(self.tickets()[0]['phase'], 'created')

    def test_saturated_worker_does_not_consume_attempt_until_child_reaped(self):
        stop, calls, saturated = threading.Event(), queue.Queue(), threading.Event()
        children = []
        admit = dispatch.Receipts.admit
        def observe_limit(receipts, kind):
            admitted = admit(receipts, kind)
            if not admitted and kind == 'alarm':
                saturated.set()
            return admitted
        def launch(profile,target,text):
            child = subprocess.Popen([sys.executable,'-c','import sys;sys.stdin.read()'],
                                      stdin=subprocess.PIPE,stdout=subprocess.PIPE)
            children.append(child)
            calls.put(text)
            return child
        with patch.object(dispatch,'MAX_CHILDREN',1), patch.object(dispatch.Receipts,'admit',observe_limit), ThreadPoolExecutor(1) as pool:
            worker = pool.submit(dispatch.serve,'erhua',path=self.path,stop=stop.is_set,resolve=self.resolve,launch=launch)
            try:
                listen.on_report(self.db,[dp(SMOKE,'alarm',state.now_ms())]); calls.get(timeout=2)
                at = state.now_ms()
                listen.on_report(self.db,[dp(SMOKE,'normal',at)])
                listen.on_report(self.db,[dp(CO,'alarm',at)])
                self.assertTrue(saturated.wait(2))
                self.assertEqual(self.db.execute('SELECT count(*) FROM deliveries').fetchone()[0],1)
                children[0].stdin.close()
                self.assertIn('一氧化碳',calls.get(timeout=2))
                self.assertEqual(tuple(self.db.execute('SELECT ordinal,attempt FROM deliveries ORDER BY started_at DESC LIMIT 1').fetchone()), (1,1))
            finally:
                stop.set()
                for child in children:
                    if not child.stdin.closed:
                        child.stdin.close()
            worker.result(timeout=3)
        self.assertEqual(len(children),2)

    def test_fixed_erhua_command_reaches_simulated_platform_then_records_id(self):
        home, target = self.path.parent, self.targets['erhua']
        fake = home / 'hermes-offline'
        # A shebang cannot quote a Python executable path containing spaces.
        fake.write_text(f"""#!/bin/sh
exec {shlex.quote(sys.executable)} - "$@" <<'PY'
""" + '''import json,sys
from pathlib import Path
Path('argv.json').write_text(json.dumps(sys.argv[1:]))
print(json.dumps({'success':True,'raw_response':{'code':0,'data':{'isSendSuccess':1,'msgServerId':98765,'toId':'community-fixture'}}}))
PY
''')
        fake.chmod(0o700)
        self.push(dp(CO,'alarm',self.now+1),offset=2)
        loops = iter([False, False, True])
        # Only the executable is replaced on the dispatch path. The home and
        # digest belong to the isolated fixture; no real group or account is read.
        with patch.object(dispatch,'HERMES',str(fake)), patch.object(binding,'HOME',home), patch.object(
                binding,'COMMUNITY_SHA256',hashlib.sha256(target.encode()).hexdigest()):
            dispatch.serve('erhua',path=self.path,stop=lambda:next(loops),resolve=self.resolve)
        argv = json.loads((home/'argv.json').read_text())
        self.assertEqual(argv[:-1],['-p','erhua','send','--json','--to',target])
        self.assertIn('一氧化碳',argv[-1]); self.assertIn('第 1/3',argv[-1])
        row = self.db.execute('SELECT profile,status,receipt,intent_at,launched_at,completed_at FROM deliveries').fetchone()
        self.assertEqual(tuple(row)[:3], ('erhua','accepted','98765'))
        self.assertLessEqual(row['intent_at'],row['launched_at']); self.assertLessEqual(row['launched_at'],row['completed_at'])
