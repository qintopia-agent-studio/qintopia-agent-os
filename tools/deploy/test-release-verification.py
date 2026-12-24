"""Offline integration: real request, runner, evidence collector, waiter and summary."""
import hashlib
import hmac
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / 'deploy/runner'
sys.path.insert(0, str(RUNNER))
from release_evidence import SERVICES, read

BASE, TARGET = 'a' * 40, 'b' * 40
SCOPE = 'sidecar-runtime,deploy-bundle,hermes-plugins'
SYSTEM = 'qintopia-system-services'


def script(path, body):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text('#!/bin/bash\nset -eu\n' + body + '\n')
    path.chmod(0o755)


class Verification(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = root = Path(temp.name).resolve()
        self.request = root / 'request.json'
        self.runner = root / 'qintopia-agent-os-deploy-runner'
        self.verified = root / 'verified.json'
        self.env = dict(PATH=f'{root}:{os.environ["PATH"]}', HOME=str(root),
                        DEPLOY_LIVE_REQUEST='1', DEPLOY_VERIFIED_BASE=BASE,
                        DEPLOY_COMMIT_SHA=TARGET, DEPLOY_RELEASE_SCOPE=SCOPE,
                        DEPLOY_RESTART_TARGETS=SYSTEM, DEPLOY_REQUEST_SIGNING_KEY='fixture',
                        DEPLOY_REQUEST_SIGNING_KEY_ID='production', TENCENT_COS_BUCKET='fixture',
                        TENCENT_COS_REGION='fixture', QINTOPIA_COS_ENV_FILE=str(root / 'missing'),
                        QINTOPIA_RELEASE_ROOT=str(root), QINTOPIA_DEPLOY_RUNNER_STATE_DIR=str(root / 'state'),
                        FORMAL_DEPLOYMENT='true', SUBMISSION='success', RECEIPT='success', TARGET_SHA=TARGET, EVENT_SHA=TARGET,
                        GITHUB_STEP_SUMMARY=str(root / 'summary'), GITHUB_EVENT_NAME='release')

    def call(self, *args, ok=True, **env):
        result = subprocess.run(args, cwd=self.root, env={**self.env, **env},
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
        return result.stdout

    def simulate(self, mode):
        root = self.root
        (root / 'deploy/runner').mkdir(parents=True)
        shutil.copy(RUNNER / 'deploy-request.schema.json', root / 'deploy/runner')
        dry = mode == 'preview'
        self.env.update(DEPLOY_DRY_RUN=str(dry).lower(), FORMAL_DEPLOYMENT=str(not dry).lower())
        self.call('node', ROOT / 'tools/deploy/create-deploy-request.mjs', '--output', self.request)
        req = read(self.request)
        self.assertEqual(req['schema_version'], 1 if dry else 2)
        self.runner.write_text((RUNNER / self.runner.name).read_text().replace(
            '/etc/systemd/system/', str(root / 'units') + '/'))
        (root / 'release_evidence.py').write_text((RUNNER / 'release_evidence.py').read_text().replace(
            "Path('/proc')", "Path('proc')"))
        for name in ['flock', 'quiesce-space-automation-runtime.sh', 'management-ui-lifecycle.sh']:
            script(root / name, 'exit 0')
        script(root / 'readlink', '''python3 -c 'import pathlib,sys; print(pathlib.Path(sys.argv[-1]).resolve())' "$@"''')
        script(root / 'systemctl', '''if [[ $1 == show ]]; then /bin/cat "proc/$2"; fi''')
        script(root / 'promote-release.sh', f'''[[ " $* " != *' --dry-run '* ]] || exit 0
ln -s {BASE} previous
python3 -c 'import os; os.symlink("{TARGET}", "next"); os.replace("next", "current")' ''')
        script(root / 'rollback-release.sh', f'''python3 -c 'import os; os.symlink("{BASE}", "back"); os.replace("back", "current"); os.unlink("previous")' ''')
        script(root / 'smoke-release.sh', 'python3 restart.py rollback')
        (root / 'current').symlink_to(BASE)
        (root / 'restart.py').write_text(f'''import sys, time
from pathlib import Path
sha = Path('current').resolve().name
for pid, (name, command) in enumerate({SERVICES!r}.items(), 100):
    if pid == 102 and ((sys.argv[1] == 'forward' and '{mode}' in ('old','broken')) or
                       (sys.argv[1] == 'rollback' and '{mode}' == 'broken')):
        continue
    path = Path('proc') / str(pid)
    path.mkdir(exist_ok=True, parents=True)
    exe = path / 'exe'
    exe.unlink(missing_ok=True)
    exe.symlink_to(Path(sha, 'sidecar/qintopia-message-sidecar').resolve())
    (path / 'cmdline').write_bytes(b'bin\\0' + command.encode() + b'\\0')
    (path / 'environ').write_text('QINTOPIA_DEPLOYED_COMMIT_SHA=' + sha)
    Path('proc', name+'.service').write_text(f'MainPID={{pid}}\\nActiveState=active\\nExecMainStartTimestampMonotonic={{time.clock_gettime_ns(time.CLOCK_MONOTONIC)//1000}}\\n')
''')
        for sha in [BASE, TARGET]:
            binary = root / sha / 'sidecar/qintopia-message-sidecar'
            binary.parent.mkdir(parents=True)
            binary.write_text(sha)
            manifest = dict.fromkeys(['commit_sha', 'release_sha', 'runtime_sha', 'deploy_bundle_sha'], sha)
            manifest.update(runtime_artifact_profile='huabaosi-production', request_id=req['request_id'],
                            previous_sha=BASE if sha == TARGET else '', release_scope=SCOPE.split(','),
                            restart_targets=[SYSTEM])
            (root / sha / 'manifest.json').write_text(json.dumps(manifest))
            local = root / sha / 'deploy/runner'
            script(local / 'install-release-systemd-units.sh', 'exit 0')
            script(local / 'smoke-release.sh', 'python3 restart.py forward')
            script(local / 'qintopia-agent-os-deploy-runner.service.d/10-recovery-hold.conf', 'exit 0')
        self.call('python3', 'restart.py', 'base')
        self.call('bash', self.runner, '--request-file', self.request, ok=mode in ('ok', 'preview'))
        self.result = root / 'state/results' / (req['request_id'] + '.json')
        receipt = read(self.result)
        self.assertEqual(receipt['status'], dict(ok='succeeded', preview='dry_run_succeeded',
                                                old='rolled_back', broken='failed')[mode], receipt)
        self.assertEqual((root / 'current').resolve().name, TARGET if mode == 'ok' else BASE)
        self.env.update(DEPLOY_VERIFIED_RESULT=str(self.verified))
        self.verify()
        return receipt

    def verify(self, ok=True):
        self.verified.unlink(missing_ok=True)
        self.call('bash', RUNNER / 'wait-deploy-result.sh', '--request-file', self.request,
                  '--result-file', self.result, ok=ok)
        self.assertEqual(self.verified.exists(), ok)

    def render(self, ok=True, **env):
        result = self.call('python3', '-B', RUNNER / 'release_evidence.py', 'summary', self.request, ok=ok, **env)
        self.assertIn('业务验收：未执行', result)
        return result

    def test_preview(self):
        self.simulate('preview')
        self.assertIn('仅预演通过', self.render())
        self.assertFalse((self.root / 'previous').exists())
        for mode in ['', 'unknown', 'true']:
            self.assertIn('禁止重放', self.render(False, FORMAL_DEPLOYMENT=mode))
        self.assertIn('禁止重放', self.render(False, TARGET_SHA=BASE))
        self.assertIn('禁止重放', self.render(False, EVENT_SHA=BASE))

    def test_pointer_replacement_during_collection(self):
        self.simulate('ok')
        from unittest.mock import patch
        import release_evidence
        def sample(name):
            pid = 100 + list(SERVICES).index(name)
            if pid == 102 and not getattr(sample, "changed", False):
                sample.changed = True
                (self.root / 'replacement').symlink_to(TARGET)
                (self.root / 'replacement').replace(self.root / 'current')
            return pid, 1
        with patch.object(release_evidence, 'unit', side_effect=sample):
            with self.assertRaisesRegex(ValueError, 'current changed'):
                release_evidence.collect(self.root, TARGET, 0, self.root / 'proc')

    def test_forward_and_untrusted_results(self):
        receipt = self.simulate('ok')
        self.assertIn('指针已切换', self.render())
        self.assertIn('禁止重放', self.render(False, RECEIPT='failure'))
        for key, value in [('release_sha', BASE), ('current_target', str(self.root / BASE)), ('current_target', TARGET), ('checks', receipt['checks'][:1]),
                           ('finished_at', '2000-01-01T00:00:00Z')]:
            altered = {**receipt, key: value}
            meta = dict(altered.pop('signature'), signed_at=altered['finished_at'])
            del meta['value']
            raw = json.dumps(dict(result=altered, signature=meta), sort_keys=True, separators=(',', ':'))
            altered['signature'] = dict(meta, value=hmac.new(b'fixture', raw.encode(), hashlib.sha256).hexdigest())
            self.result.write_text(json.dumps(altered))
            self.verify(key != 'release_sha')
            self.assertIn('禁止重放', self.render(False))
        receipt['previous_sha'] = TARGET
        self.result.write_text(json.dumps(receipt))
        self.verify(False)
        self.assertIn('禁止重放', self.render(False))

    def test_timeout(self):
        self.simulate('preview')
        self.verified.unlink()
        fake = self.root / 'coscli'
        script(fake, '[[ $1 == config ]]')
        result = subprocess.run(['bash', RUNNER / 'wait-deploy-result.sh', '--request-file', self.request],
                                cwd=self.root, capture_output=True, timeout=10,
                                env=dict(self.env, COSCLI_PATH=str(fake), DEPLOY_RESULT_TIMEOUT_SECONDS='1',
                                         DEPLOY_RESULT_POLL_SECONDS='1', TENCENT_COS_SECRET_ID='test',
                                         TENCENT_COS_SECRET_KEY='fixture'))
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertFalse(self.verified.exists())
        self.assertIn('禁止重放', self.render(False, RECEIPT='failure'))

    def test_old_process_rolls_back(self):
        self.simulate('old')
        self.assertIn('回滚已核验', self.render(False, RECEIPT='failure'))

    def test_incomplete_restore(self):
        receipt = self.simulate('broken')
        self.assertEqual(receipt['rollback']['status'], 'failed')
        self.assertIn('回滚失败', self.render(False, RECEIPT='failure'))
        self.assertEqual((self.root / 'state/recovery/hold').read_text().strip(), receipt['request_id'])

    def test_invocation_window(self):
        import time
        self.call('git', 'init', '-q')
        rules = self.root / 'deploy/restart-target-rules.yaml'
        rules.parent.mkdir()
        source = (ROOT / 'deploy/restart-target-rules.yaml').read_text()
        rules.write_text(source.replace('comfort_ledger_version: 2', ''))
        worker = self.root / 'workflows/comfort-reminder/comfort_settings.py'
        worker.parent.mkdir(parents=True)
        manifest = worker.with_name('workflow.yaml')
        manifest.write_text('description: before\nsource: settings')
        def commit(text):
            worker.write_text(text)
            self.call('git', 'add', '.', ':!summary')
            self.call('git', '-c', 'user.name=Test', '-c', 'user.email=test@example.org', 'commit', '-qm', 'test')
            sha = self.call('git', 'rev-parse', 'HEAD').strip()
            self.call('git', 'update-ref', 'refs/remotes/origin/master', sha)
            self.call('git', 'tag', '-f', 'v1.0.1', sha)
            return sha
        base = commit('old')
        rules.write_text(source)
        manifest.write_text('description: after\nsource: settings')
        sha = commit('new')
        def check(ok, **env):
            self.call('node', ROOT / 'tools/deploy/preflight-release.mjs', *([sha]*4),
                      SCOPE, SYSTEM, 'v1.0.1', VERIFIED_RELEASE_BASE=base, ok=ok, **env)
        check(True, FORMAL_DEPLOYMENT='false')
        check(False)
        check(False, GITHUB_EVENT_NAME='workflow_dispatch')
        now = int(time.time())
        note = f'held:{base}:{sha}:{now}:' + 'a'*64
        for value in (note.replace(base, sha), note.replace(str(now), str(now-2000)), note + ':other', note):
            check(value == note, GITHUB_EVENT_NAME='workflow_dispatch', ROLLBACK_ENABLED='true', INPUT_NOTES=value)
        check(False, INPUT_NOTES=note, ROLLBACK_ENABLED='true')
        check(False, GITHUB_EVENT_NAME='workflow_dispatch', INPUT_NOTES=note, ROLLBACK_ENABLED='false')
        base = sha
        sha = commit('compatible')
        check(True)
        manifest.write_text('description: after\nsource: plugin')
        sha = commit('replaced')
        check(False)

    def test_preflight_with_override(self):
        self.call('git', 'init', '-q')
        def commit(file):
            path = self.root / file
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text('changed')
            self.call('git', 'add', '.', ':!summary')
            self.call('git', '-c', 'user.name=Test', '-c', 'user.email=test@example.org', 'commit', '-qm', 'test')
            return self.call('git', 'rev-parse', 'HEAD').strip()
        (self.root / 'deploy').mkdir()
        shutil.copy(ROOT / 'deploy/restart-target-rules.yaml', self.root / 'deploy')
        worker = self.root / 'workflows/erhua-morning-brief/morning_brief_renderer.py'
        worker.parent.mkdir(parents=True)
        worker.write_text('original')
        base = commit('README.md')
        self.call('git', 'tag', 'v1.0.0')
        def preflight(file, ok):
            sha = commit(file)
            self.call('git', 'update-ref', 'refs/remotes/origin/master', sha)
            self.call('git', 'tag', '-f', 'v1.0.1', sha)
            return self.call('node', ROOT / 'tools/deploy/preflight-release.mjs', *([sha] * 4),
                             SCOPE, SYSTEM, 'v1.0.1', VERIFIED_RELEASE_BASE=base, ok=ok)
        preflight('skills/qiwe/tests/test_isolated.py', False)

        self.assertIn('verified-base=' + base, preflight('workflows/erhua-morning-brief/morning_brief_renderer.py', True))
        self.assertIn('verified-base=' + base, preflight('deploy/runner/example.sh', True))
        self.call('git', 'tag', 'v1.0.2')
        preflight('runtime/postgres/migration.sql', False)
        self.call('git', 'tag', 'v1.0.3')
        # A published but undeployed migration remains in scope.
        preflight('deploy/runner/after_migration.sh', False)
        sha = self.call('git', 'rev-parse', 'HEAD').strip()
        for event in ('release', 'workflow_dispatch'):
            self.call('git', 'update-ref', 'refs/remotes/origin/master', base)
            self.call('node', ROOT / 'tools/deploy/preflight-release.mjs', *([sha] * 4),
                      SCOPE, SYSTEM, 'v1.0.1', VERIFIED_RELEASE_BASE=base,
                      GITHUB_EVENT_NAME=event, ok=False)
            self.assertIn('master、检出', (self.root / 'summary').read_text())
        preflight('unknown/new.bin', False)
        self.assertIn('未登记路径', (self.root / 'summary').read_text())
        self.call('git', 'rm', 'unknown/new.bin')
        preflight('skills/qiwe/plugin.py', False)
        self.assertIn('二花 Gateway', (self.root / 'summary').read_text())


if __name__ == '__main__':
    unittest.main(verbosity=2)
