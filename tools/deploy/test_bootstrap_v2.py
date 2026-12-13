"""Offline request and receipt checks for Runner takeover."""
import hashlib
import hmac
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'deploy/runner'))
import bootstrap_v2 as b
import release_evidence as evidence


def sign(body, kind='request'):
    signature = dict(algorithm='hmac-sha256', key_id='test', signed_at=body.get('created_at', body.get('finished_at')),
                     issuer='github-actions' if kind == 'request' else 'qintopia-deploy-runner')
    payload = json.dumps({kind: body, 'signature': signature}, separators=(',', ':'), sort_keys=True)
    return dict(body, signature=dict(signature, value=hmac.new(b'fixture', payload.encode(), hashlib.sha256).hexdigest()))


class Bootstrap(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, DEPLOY_REQUEST_SIGNING_KEY='fixture', DEPLOY_REQUEST_SIGNING_KEY_ID='test')
        env.start()
        self.addCleanup(env.stop)
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.now = datetime.now(timezone.utc)
        self.rid = 'deploy-20261213T123000Z-1234567'
        self.req = dict(schema_version=2, request_id=self.rid, environment='production',
                        repository='qintopia-agent-studio/qintopia-agent-os', created_at=self.now.isoformat(),
                        expires_at=(self.now + timedelta(minutes=5)).isoformat(), verified_base=b.CURRENT,
                        commit_sha=b.TARGET, runtime_sha=b.TARGET, deploy_bundle_sha=b.TARGET, release_sha=b.TARGET,
                        runtime_artifact_profile='huabaosi-production', restart_targets=['qintopia-system-services'],
                        release_scope=['sidecar-runtime', 'deploy-bundle', 'hermes-plugins'],
                        rollback_on_smoke_failure=True, dry_run=False)

    def test_modes(self):
        b.check_request(sign(self.req), self.rid, False, self.now)
        preview = dict(self.req, schema_version=1, dry_run=True)
        del preview['verified_base']
        b.check_request(sign(preview), self.rid, True, self.now)
        with self.assertRaises(ValueError):
            b.check_request(sign(preview), self.rid, False, self.now)

    def test_invalid(self):
        for change in [dict(runtime_sha=b.CURRENT), dict(verified_base=b.PREVIOUS), dict(schema_version=1),
                       dict(request_id=self.rid+'1'), dict(rollback_on_smoke_failure=False),
                       dict(expires_at=self.now.isoformat()), dict(release_scope=['deploy-bundle'])]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                b.check_request(sign(dict(self.req, **change)), self.rid, False, self.now)
        with self.assertRaisesRegex(ValueError, 'signature'):
            b.check_request(dict(sign(self.req), dry_run=True), self.rid, False, self.now)

    def receipt(self, rollback=False):
        sha = b.CURRENT if rollback else b.TARGET
        result = dict(self.req, status='rolled_back' if rollback else 'succeeded',
                      started_at=self.now.isoformat(), finished_at=self.now.isoformat(),
                      previous_sha=b.CURRENT, current_target=str(b.ROOT / sha),
                      rollback=dict(attempted=False, status='not_needed'))
        if rollback:
            result['rollback'] = dict(attempted=True, status='succeeded', target=str(b.ROOT / sha))
        processes = {name: [100+i, 200] for i, name in enumerate(evidence.SERVICES)}
        result['checks'] = [dict(name='deploy-runner', status='failed' if rollback else 'passed',
                                 detail=json.dumps(dict(promoted_current=True))),
                            dict(name='release-processes', status='passed',
                                 detail=json.dumps(dict(sha=sha, since=100, processes=processes)))]
        return result

    def test_receipt_and_partial_restart(self):
        for rollback in (False, True):
            result = self.receipt(rollback)
            self.assertEqual(b.check_receipt(self.req, sign(result, 'result')), result['status'])
            item = result['checks'][1]
            data = json.loads(item['detail'])
            next(iter(data['processes'].values()))[1] = 99
            item['detail'] = json.dumps(data)
            with self.assertRaisesRegex(ValueError, 'old process'):
                b.check_receipt(self.req, sign(result, 'result'))

    def test_failed_restore_and_forged_receipt(self):
        result = self.receipt(True)
        result['rollback']['status'] = 'failed'
        with self.assertRaisesRegex(ValueError, 'rollback failed'):
            b.check_receipt(self.req, sign(result, 'result'))
        forged = sign(result, 'result')
        forged['status'] = 'succeeded'
        with self.assertRaisesRegex(ValueError, 'signature'):
            b.check_receipt(self.req, forged)

    def test_bad_archive(self):
        path = self.root / 'bad.zip'
        path.write_bytes(b'not a build')
        with self.assertRaises(ValueError):
            b.assemble(path, self.root / 'target')
        self.assertFalse((self.root / 'target').exists())

    def test_replay_and_interrupted_write(self):
        for name in ('complete', 'interrupted'):
            marker = self.root / name
            if name == 'complete':
                b.record_once(marker, {'request_id': self.rid})
            else:
                marker.touch()
            with self.assertRaises(FileExistsError):
                b.record_once(marker, {})


class Lifecycle(unittest.TestCase):
    def setUp(self):
        from contextlib import ExitStack
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.fixture = Bootstrap()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        root = self.fixture.root.resolve()
        state = root / 'state'
        window = state / 'bootstrap-v2'
        window.mkdir(parents=True, mode=0o700)
        (window / 'build.zip').write_bytes(b'fixture')
        for queue in ('claimed', 'pending', 'processed', 'failed'):
            (state / 'requests' / queue).mkdir(parents=True)
        (state / 'results').mkdir()
        self.timer = 'active'
        self.stack.enter_context(patch.multiple(b, ROOT=root, STATE=state, WINDOW=window,
            GUARD=root / 'unit.d/guard.conf', ZIP_DIGEST=hashlib.sha256(b'fixture').hexdigest(),
            prop=self.prop, control=self.control, assemble=lambda archive, stage: stage.mkdir(),
            rename_exclusive=lambda src, dst: src.rename(dst)))
        if os.geteuid() != 0:
            # Simulate root ownership only for the private fixture directory.
            stat = Path.stat
            def fixture_stat(path, **kwargs):
                info = stat(path, **kwargs)
                if path != window:
                    return info
                fields = list(info)
                fields[4] = 0
                return os.stat_result(fields)
            self.stack.enter_context(patch.object(Path, 'stat', fixture_stat))
            self.stack.enter_context(patch.object(os, 'geteuid', return_value=0))
        self.live = dict(sha=b.CURRENT, since=0, processes={k: [i+10, 50] for i,k in enumerate(evidence.SERVICES)})
        self.stack.enter_context(patch.object(evidence, 'collect', side_effect=lambda *args: self.live))
        for sha in (b.CURRENT, b.PREVIOUS):
            (root / sha).mkdir()
            b.record_once(root / sha / 'manifest.json', dict(release_sha=sha))
        self.point(b.CURRENT, b.PREVIOUS)

    def point(self, current, previous):
        for name, sha in [('current', current), ('previous', previous)]:
            temp = b.ROOT / ('next-' + name)
            temp.symlink_to(b.ROOT / sha)
            temp.replace(b.ROOT / name)

    def prop(self, unit, key):
        return {'ActiveState': self.timer if unit == b.TIMER else 'inactive', 'UnitFileState': 'enabled',
                'DropInPaths': str(b.GUARD) if b.GUARD.exists() else '', 'NeedDaemonReload': 'no'}[key]

    def control(self, action, *args):
        if action in ('stop', 'start'):
            self.assertEqual(args, (b.TIMER,))
            self.timer = 'active' if action == 'start' else 'inactive'

    def simulate(self, mode, rollback=False):
        preview = mode == 'preview'
        req = dict(self.fixture.req, created_at=datetime.now(timezone.utc).isoformat())
        if preview:
            req.update(request_id=req['request_id']+'a', dry_run=True, schema_version=1)
            del req['verified_base']
        rid = req['request_id']
        pending = b.STATE / 'requests/pending' / (rid+'.json')
        b.record_once(pending, sign(req))
        import fcntl
        with (b.STATE/'poller.lock').open('a') as poll, (b.STATE/'deploy.lock').open('a') as deploy:
            for stream in (poll, deploy):
                fcntl.flock(stream, fcntl.LOCK_EX)
            real_fstat, real_flock = os.fstat, fcntl.flock
            mapping = {9: poll.fileno(), 7: deploy.fileno()}
            with patch.object(os, 'fstat', lambda fd: real_fstat(mapping.get(fd, fd))), patch.object(
                    fcntl, 'flock', lambda fd, flags: real_flock(mapping.get(fd, fd), flags) if isinstance(fd,int) else real_flock(fd,flags)):
                b.authorize(mode, rid)
        result = self.fixture.receipt(rollback)
        result.update(request_id=rid, started_at=req['created_at'], finished_at=datetime.now(timezone.utc).isoformat())
        if preview:
            result.update(status='dry_run_succeeded', current_target=str(b.ROOT/b.CURRENT), checks=result['checks'][:1])
        else:
            self.point(b.TARGET, b.CURRENT)
            if rollback:
                self.point(b.CURRENT, b.PREVIOUS)
            self.live = json.loads(result['checks'][1]['detail'])
        pending.rename(b.STATE/'requests'/('failed' if rollback else 'processed')/pending.name)
        b.record_once(b.STATE/'results'/pending.name, sign(result, 'result'))
        b.lifecycle('accept-'+mode)

    def test_abort_unstarted(self):
        b.lifecycle('prepare')
        b.lifecycle('abort-before-dispatch')
        self.assertEqual(self.timer, 'active')
        self.assertFalse(b.GUARD.exists())
        with self.assertRaises(ValueError):
            b.lifecycle('arm-preview')

    def test_abort_refuses_uncertain_dispatch(self):
        b.lifecycle('prepare')
        b.lifecycle('arm-preview')
        for action in ('arm-preview', 'abort-before-dispatch'):
            with self.assertRaisesRegex(ValueError, 'dispatch may have started'):
                b.lifecycle(action)
        self.assertEqual(self.timer, 'inactive')
        self.assertTrue(b.GUARD.exists())

    def test_abort_refuses_drift(self):
        b.lifecycle('prepare')
        self.live['processes'].clear()
        with self.assertRaisesRegex(ValueError, 'baseline drift'):
            b.lifecycle('abort-before-dispatch')
        self.assertTrue(b.GUARD.exists())

    def test_forward(self):
        b.lifecycle('prepare')
        b.lifecycle('arm-preview')
        self.simulate('preview')
        self.simulate('formal')
        b.lifecycle('finish')
        b.lineage(b.TARGET,b.CURRENT)
        self.assertEqual(self.timer, 'active')

    def test_restored(self):
        b.lifecycle('prepare')
        b.lifecycle('arm-preview')
        self.simulate('preview')
        self.simulate('formal', True)
        b.lifecycle('finish')
        b.lineage(b.CURRENT,b.PREVIOUS)
        self.assertEqual(self.timer, 'active')

    def test_resume_timer_only(self):
        b.lifecycle('prepare')
        b.lifecycle('arm-preview')
        self.simulate('preview')
        self.simulate('formal')
        def fail_start(action, *args):
            if action == 'start':
                raise RuntimeError('timer unavailable')
            self.control(action, *args)
        with patch.object(b, 'control', fail_start), self.assertRaisesRegex(RuntimeError, 'timer unavailable'):
            b.lifecycle('finish')
        self.assertTrue((b.WINDOW/'closed').exists())
        self.assertFalse((b.WINDOW/'resumed').exists())
        with patch.object(b, 'install_candidate') as install:
            b.lifecycle('finish')
            install.assert_not_called()
        self.assertEqual(self.timer, 'active')
        self.timer = 'inactive'
        with self.assertRaisesRegex(ValueError, 'already resumed'):
            b.lifecycle('finish')

    def test_interrupted(self):
        b.lifecycle('prepare')
        (b.STATE/'requests/claimed/unfinished.json').touch()
        with self.assertRaisesRegex(ValueError, 'unfinished request'):
            b.lifecycle('finish')
        self.assertEqual(self.timer, 'inactive')
        self.assertTrue(b.GUARD.exists())


if __name__ == '__main__':
    unittest.main()
