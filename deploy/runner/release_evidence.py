"""Collect under the deployment lock; render only waiter-authenticated results."""
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

SERVICES = {
    'qintopia-message-sidecar': 'run',
    'qintopia-message-embedding-worker': 'run-embedding-worker',
    'qintopia-message-identity-worker': 'run-identity-worker',
    'qintopia-agentos-raw-archive-worker': 'run-raw-archive-worker',
    'qintopia-agentos-event-signal-worker': 'run-event-signal-worker',
    'qintopia-agentos-graph-projection-worker': 'run-graph-projection-worker',
    'qintopia-agentos-member-profile-worker': 'run-member-profile-worker',
    'qintopia-agentos-daily-digest-worker': 'agentos-daily-digest-worker',
    'qintopia-agentos-daily-digest-publisher': 'run-daily-digest-publisher-worker',
}
SHA = re.compile('[a-f0-9]{40}')


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(path):
    return json.loads(Path(path).read_text(encoding='utf8'))


def unit(name):
    fields = subprocess.check_output([
        'systemctl', 'show', name + '.service',
        '--property=MainPID,ActiveState,ExecMainStartTimestampMonotonic',
    ], text=True, timeout=5)
    values = dict(line.split('=', 1) for line in fields.splitlines())
    pid = int(values['MainPID'])
    require(values['ActiveState'] == 'active' and pid > 1, name)
    return pid, int(values['ExecMainStartTimestampMonotonic'])


def collect(root, sha, since, proc=Path('/proc')):
    root = root.resolve(strict=True)
    release = root / sha
    current = root / 'current'
    before = current.lstat()
    require(current.is_symlink() and current.resolve(strict=True) == release, 'current')
    binary = release / 'sidecar/qintopia-message-sidecar'
    require(binary.resolve(strict=True) == binary, 'unexpected executable path')
    manifest = read(release / 'manifest.json')
    for key in ('release_sha', 'runtime_sha', 'commit_sha', 'deploy_bundle_sha'):
        require(manifest[key] == sha, key)
    require(manifest['runtime_artifact_profile'] == 'huabaosi-production', 'profile')
    processes = {}
    for name, command in SERVICES.items():
        pid, started = unit(name)
        process = proc / str(pid)
        require(started > since and (process / 'exe').samefile(binary), name)
        require((process / 'cmdline').read_bytes().split(b'\0')[1] == command.encode(), name)
        marker = f'QINTOPIA_DEPLOYED_COMMIT_SHA={sha}'.encode()
        require(marker in (process / 'environ').read_bytes().split(b'\0'), name)
        processes[name] = (pid, started)
    require(len({p for p, _ in processes.values()}) == len(SERVICES), 'duplicate process')
    for name, identity in processes.items():
        require(unit(name) == identity, name)
    # Reading a symlink may change atime. Compare its identity and change time only.
    require(current.resolve(strict=True) == release, 'current target changed')
    after = current.lstat()
    require(os.path.samestat(before, after) and before.st_ctime_ns == after.st_ctime_ns,
            'current changed')
    return {'sha': sha, 'since': since, 'processes': processes}


def stamp(value):
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(parsed.tzinfo is not None, 'missing timezone')
    return parsed


def verify_processes(result, sha, *, restored=False):
    evidence, = [item for item in result['checks'] if item['name'] == 'release-processes']
    data = json.loads(evidence['detail'])
    require(evidence['status'] == 'passed' and data['sha'] == sha, 'process version')
    require(set(data['processes']) == set(SERVICES), 'incomplete coverage')
    require(type(data['since']) is int and (data['since'] > 0 or (restored and data['since'] == 0)), 'mark')
    pids = set()
    for pid, started in data['processes'].values():
        require(type(pid) is int and pid > 1 and pid not in pids, 'pid')
        require(type(started) is int and started > data['since'], 'old process')
        pids.add(pid)


def summary(request_path):
    env = os.environ
    print('- 业务验收：未执行，须另行确认')
    mode = env.get('FORMAL_DEPLOYMENT')
    require(mode in ('true', 'false'), 'deployment mode')
    formal = mode == 'true'
    print('##', '正式部署' if formal else '预演 · 不切换生产')
    print('- 来源：', '版本已发布' if env.get('GITHUB_EVENT_NAME') == 'release' else '手动请求')
    print('- 核验时间：', datetime.now(timezone.utc).isoformat())
    target = env.get('TARGET_SHA', '')
    expected = env['EVENT_SHA']
    print('- 目标提交：', expected if SHA.fullmatch(expected) else '未解析')
    print('- 重启范围：', env.get('TARGETS') or '见预检')
    if formal and env.get('TARGETS') == 'qintopia-system-services':
        print('- 待核验服务：', '、'.join(SERVICES))
    if env['SUBMISSION'] == 'skipped':
        print('- 未下发；实际版本未知，未重启、未回滚。检查预检和审批。')
        return 1
    req = read(request_path)
    print('- 请求：', req['request_id'], '；目标版本：', req['release_sha'])
    require(SHA.fullmatch(target) and req['commit_sha'] == target == expected, 'event target')
    require(req['dry_run'] is (not formal), 'request mode')
    result = read(env['DEPLOY_VERIFIED_RESULT'])
    require(result['request_id'] == req['request_id'], 'request')
    now = datetime.now(timezone.utc)
    start, end = stamp(result['started_at']), stamp(result['finished_at'])
    require(stamp(req['created_at']) - timedelta(seconds=1) <= start <= end <= now + timedelta(seconds=30), 'clock')
    require(now - end <= timedelta(minutes=5) and max(now, end) <= stamp(req['expires_at']), 'expired')
    pointer = Path(result.get('current_target') or '')
    actual = pointer.name
    if result['status'] in ('succeeded', 'rolled_back'):
        require(pointer.is_absolute() and '..' not in pointer.parts, 'pointer')
    print('- 回执时间：', end.isoformat(), '；实际指针：', actual if SHA.fullmatch(actual) else '未知')
    rollback = result['rollback']
    status = result['status']
    if status in ('failed', 'rolled_back'):
        runner, = [c for c in result['checks'] if c['name'] == 'deploy-runner']
        failure = json.loads(runner.get('detail', '{}'))
        stage = failure.get('failure_stage', 'unknown')
        if re.fullmatch('[a-z-]+', stage):
            print('- 失败阶段：', stage)
        if status == 'rolled_back' and rollback['attempted'] is True and rollback['status'] == 'succeeded':
            require(actual == req['verified_base'] and rollback['target'] == str(pointer), 'rollback version')
            verify_processes(result, actual, restored=failure.get('promoted_current') is False)
            print('- 部署失败，回滚已核验，旧版九项服务已恢复。检查失败阶段后重新审批。')
        elif rollback['status'] == 'failed':
            print('- 回滚失败，进程状态未知。保留恢复锁，人工核对指针与进程，禁止重放。')
        else:
            print('- 请求失败，加载和恢复未确认。核对原请求、基线与失败阶段，禁止重放。')
        return 1
    require(env['SUBMISSION'] == env['RECEIPT'] == 'success', 'workflow')
    require(rollback.get('attempted') is False, 'rollback flag')
    require(rollback == {'attempted': False, 'status': 'not_needed'}, 'rollback')
    require(result['checks'] and all(c['status'] == 'passed' for c in result['checks']), 'checks')
    require(any(c['name'] == 'deploy-runner' for c in result['checks']), 'runner')
    if not formal:
        require(status == 'dry_run_succeeded', 'mode')
        print('- 仅预演通过，未切换、未重启、未回滚。正式部署须独立授权。')
    else:
        require(status == 'succeeded' and req['schema_version'] == 2, 'mode')
        require(actual == req['release_sha'] and result['previous_sha'] == req['verified_base'], 'lineage')
        verify_processes(result, actual)
        print('- 指针已切换，未回滚。以下服务均已加载目标版本，请进行业务验收：')
        print('  ', '、'.join(SERVICES))
    return 0


if __name__ == '__main__':
    if sys.argv[1] == 'summary':
        try:
            sys.exit(summary(sys.argv[2]))
        except (OSError, KeyError, ValueError, TypeError, AttributeError):
            print('- 回执缺失、超时、过期或证据不一致。实际版本、进程生效和回滚未确认；核对原请求，禁止重放。')
            sys.exit(1)
    elif sys.argv[1] == 'mark':
        print(time.clock_gettime_ns(time.CLOCK_MONOTONIC) // 1000)
    else:
        print(json.dumps(collect(Path(sys.argv[2]), sys.argv[3], int(sys.argv[4]))))
