"""一次性 v0.3.25 接管：仅接受原始 GitHub 构建 16621705881。"""
import hashlib
import hmac
import io
import json
import os
import re
from datetime import datetime, timezone
import shutil
import tarfile
import zipfile
from pathlib import Path

PREVIOUS = '1265f0d0abb2bd9d4bc4e782f708df7026bf7c83'
CURRENT = 'ea0111a461fcf26f7a0671a445a59294f998426f'
TARGET = '1cb7278c6cc100a39ceb47bbd359b7dfeec1a1a2'
ZIP_DIGEST = '180e06fe31aab846645924e1fbfffd0cdf33c3ec89d91dff35674e018b93de1c'
RUNNER_DIGEST = 'd35c3c7f16de2bdd9ed29024dc1fac17a5b0c82de3d61cee2a6b536f6cd9c35f'
RUNNER = 'deploy/runner/qintopia-agent-os-deploy-runner'
PACKAGES = {
    'sidecar': 'sidecar-artifacts/qintopia-message-sidecar-linux-x86_64-gnu',
    'sidecar-profiles/qiwe-production': 'sidecar-artifacts/qintopia-message-sidecar-qiwe-production-linux-x86_64-gnu',
    'deploy-bundle': 'deploy-bundles/qintopia-agent-os-deploy-bundle',
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def assemble(archive, stage):
    # Verify the same immutable bytes we parse. Never extract a ZIP path directly.
    data = archive.read_bytes()
    require(hashlib.sha256(data).hexdigest() == ZIP_DIGEST, 'wrong release archive')
    stage.mkdir(mode=0o700)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for relative, prefix in PACKAGES.items():
            package = stage / relative
            package.mkdir(parents=True)
            bundle = relative == 'deploy-bundle'
            tar = ('qintopia-agent-os-deploy-bundle' if bundle else 'qintopia-message-sidecar') + '.tar.gz'
            for name in ('artifact-manifest.json', 'SHA256SUMS', tar):
                path = package / name
                path.write_bytes(z.read(f'{prefix}/{name}'))
                path.chmod(0o444)
            with tarfile.open(package / tar, 'r:gz') as source:
                for member in source:
                    name = Path(member.name)
                    require(not name.is_absolute() and '..' not in name.parts and
                            (member.isdir() or member.isfile()), 'invalid archive entry')
                    path = package / name
                    if member.isdir():
                        path.mkdir()
                    else:
                        with path.open('xb') as output:
                            shutil.copyfileobj(source.extractfile(member), output)
                        path.chmod(member.mode & 0o755)
            for line in (package / 'SHA256SUMS').read_text().splitlines():
                digest, filename = line.split()
                require(hashlib.sha256((package / filename).read_bytes()).hexdigest() == digest,
                        'package checksum mismatch')
    shutil.copytree(stage / 'deploy-bundle/payload', stage, dirs_exist_ok=True)
    for directory in stage.rglob('*'):
        if directory.is_dir():
            directory.chmod(0o755)
    require(hashlib.sha256((stage / RUNNER).read_bytes()).hexdigest() == RUNNER_DIGEST,
            'runner checksum mismatch')


def verified(document, kind):
    body = document.copy()
    signature = body.pop('signature').copy()
    value = signature.pop('value')
    issuer = {'request': 'github-actions', 'result': 'qintopia-deploy-runner'}[kind]
    key = os.environ['DEPLOY_REQUEST_SIGNING_KEY']
    key_id = os.environ['DEPLOY_REQUEST_SIGNING_KEY_ID']
    require(key and key_id and signature == {
        'algorithm': 'hmac-sha256', 'issuer': issuer, 'key_id': key_id,
        'signed_at': signature['signed_at']}, 'signature metadata')
    payload = json.dumps({kind: body, 'signature': signature}, sort_keys=True,
                         ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    expected = hmac.new(key.encode(), payload.encode(), hashlib.sha256).hexdigest()
    require(hmac.compare_digest(value, expected), 'invalid signature')
    return body


def stamp(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def check_request(document, request_id, preview, since):
    request = verified(document, 'request')
    require(re.fullmatch(r'deploy-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{7,40}', request_id)
            and request['request_id'] == request_id, 'request id')
    require(request['environment'] == 'production' and
            request['repository'] == 'qintopia-agent-studio/qintopia-agent-os' and
            all(request[k] == TARGET for k in ('commit_sha', 'runtime_sha',
                                               'deploy_bundle_sha', 'release_sha')),
            'release identity')
    require(request['runtime_artifact_profile'] == 'huabaosi-production' and
            request['restart_targets'] == ['qintopia-system-services'] and
            request['release_scope'] == ['sidecar-runtime', 'deploy-bundle', 'hermes-plugins'] and
            request['rollback_on_smoke_failure'] is True and 'release_rollback' not in request,
            'release scope')
    require(request['dry_run'] is preview and type(request['schema_version']) is int and
            request['schema_version'] == (1 if preview else 2) and
            ('verified_base' not in request if preview else request['verified_base'] == CURRENT),
            'mode or base')
    require(since <= stamp(request['created_at']) <= datetime.now(timezone.utc)
            < stamp(request['expires_at']), 'outside maintenance window')
    return request


def record_once(path, data):
    # A partial marker is also a stop condition; never retry a possibly executed request.
    with path.open('x') as output:
        json.dump(data, output, sort_keys=True)
        output.flush()
        os.fsync(output.fileno())
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


ROOT = Path('/home/ubuntu/qintopia-agent-os-releases')
STATE = Path('/var/lib/qintopia-agent-os-deploy')
WINDOW = STATE / 'bootstrap-v2'


def lineage(current, previous):
    for name, sha in [('current', current), ('previous', previous)]:
        link = ROOT / name
        require(link.is_symlink() and link.resolve(strict=True) == ROOT / sha, name)
        manifest = json.loads((ROOT / sha / 'manifest.json').read_bytes())
        require(manifest['release_sha'] == sha, 'manifest lineage')


def install_candidate(request):
    # Never adopt a preview manifest for a formal release: recovery follows request_id.
    stage = ROOT / ('.bootstrap-' + request['request_id'])
    target = ROOT / TARGET
    require(not os.path.lexists(target), 'target exists')
    assemble(WINDOW / 'build.zip', stage)
    manifest = {k: request[k] for k in ('request_id', 'commit_sha', 'release_sha', 'runtime_sha',
                                        'deploy_bundle_sha', 'runtime_artifact_profile', 'dry_run',
                                        'release_scope', 'restart_targets')}
    manifest.update(schema_version=2, previous_sha=CURRENT,
                    companion_runtime_artifact_profiles=['qiwe-production'],
                    assembled_at=datetime.now(timezone.utc).isoformat())
    record_once(stage / 'manifest.json', manifest)
    (stage / 'manifest.json').chmod(0o444)
    stage.chmod(0o755)
    rename_exclusive(stage, target)


def rename_exclusive(source, destination):
    import ctypes
    require(source.parent == destination.parent == ROOT, 'unexpected release parent')
    libc = ctypes.CDLL(None, use_errno=True)
    # Linux renameat2(AT_FDCWD, ..., RENAME_NOREPLACE); no clobber fallback.
    if libc.renameat2(-100, os.fsencode(source), -100, os.fsencode(destination), 1):
        raise OSError(ctypes.get_errno(), 'exclusive release rename failed')
    fd = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


SERVICE = 'qintopia-agent-os-deploy-runner.service'
TIMER = 'qintopia-agent-os-deploy-runner.timer'
CONSUMER = 'qintopia-agent-os-bootstrap-v2.service'
GUARD = Path('/etc/systemd/system') / (SERVICE + '.d/95-bootstrap-v2.conf')
CONDITION = f'[Unit]\nConditionPathExists=!{WINDOW}/paused\n'


def prop(unit, key):
    import subprocess
    return subprocess.check_output(['systemctl', 'show', unit, '--property=' + key, '--value'],
                                   text=True, timeout=10).strip()


def isolated():
    require(not GUARD.is_symlink() and GUARD.is_file() and GUARD.read_text() == CONDITION and
            (WINDOW / 'paused').is_file() and not os.path.lexists(WINDOW / 'closed'), 'guard')
    require(str(GUARD) in prop(SERVICE, 'DropInPaths').split() and
            prop(SERVICE, 'NeedDaemonReload') == 'no' and
            prop(SERVICE, 'ActiveState') == prop(TIMER, 'ActiveState') == 'inactive', 'old poller active')
    require(not os.path.lexists(STATE / 'recovery/hold'), 'recovery hold')


def authorize(mode, rid):
    import fcntl
    require(mode in ('preview', 'formal') and re.fullmatch(
        r'deploy-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{7,40}', rid), 'invalid mode or id')
    for fd, name in [(9, 'poller.lock'), (7, 'deploy.lock')]:
        lock = STATE / name
        require(os.path.samestat(os.fstat(fd), lock.lstat()), 'lock identity')
        with lock.open() as probe:
            try:
                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                pass
            else:
                raise ValueError('missing lock')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    lineage(CURRENT, PREVIOUS)
    require(not os.path.lexists(STATE / 'recovery/hold'), 'recovery hold')
    require(not os.path.lexists(WINDOW / 'closed'), 'closed window')
    since = stamp(json.loads((WINDOW / 'opened').read_bytes())['time'])
    require(0 <= (datetime.now(timezone.utc) - since).total_seconds() < 3600, 'stale window')
    armed = json.loads((WINDOW / 'armed').read_bytes())
    require(armed['target'] == TARGET and stamp(armed['time']) >= since, 'invalid dispatch intent')
    since = stamp(armed['time'])
    raw = (STATE / 'requests/pending' / (rid + '.json')).read_bytes()
    request = check_request(json.loads(raw), rid, mode == 'preview', since)
    isolated()
    require(list((STATE / 'requests/pending').iterdir()) == [STATE / 'requests/pending' / (rid + '.json')], 'pending')
    if mode == 'formal':
        proof = json.loads((WINDOW / 'preview.ok').read_bytes())
        require(proof['request_id'] != rid and proof['runner'] == RUNNER_DIGEST and
                proof['status'] == 'dry_run_succeeded' and stamp(request['created_at']) > stamp(proof['accepted_at']), 'preview')
    record_once(WINDOW / mode, {'request_id': rid, 'runner': RUNNER_DIGEST,
                                'request_sha256': hashlib.sha256(raw).hexdigest()})
    install_candidate(request)
    check_request(json.loads(raw), rid, mode == 'preview', since)
    isolated()


def check_receipt(request, document):
    from release_evidence import verify_processes
    result = verified(document, 'result')
    for key in ('request_id', 'environment', 'release_sha', 'commit_sha', 'runtime_sha',
                'runtime_artifact_profile', 'deploy_bundle_sha', 'release_scope', 'restart_targets'):
        require(result[key] == request[key], 'receipt identity: ' + key)
    require(stamp(request['created_at']) <= stamp(result['started_at']) <=
            stamp(result['finished_at']) <= stamp(request['expires_at']), 'receipt time')
    status = result['status']
    preview = request['dry_run']
    rollback = status == 'rolled_back'
    actual = CURRENT if preview or rollback else TARGET
    require(result['current_target'] == str(ROOT / actual), 'receipt pointer')
    if rollback:
        require(not preview and result['rollback']['attempted'] is True and
                result['rollback']['status'] == 'succeeded' and
                result['rollback']['target'] == str(ROOT / CURRENT), 'rollback failed')
        runner, = [c for c in result['checks'] if c['name'] == 'deploy-runner']
        restored = json.loads(runner['detail'])['promoted_current'] is False
        verify_processes(result, CURRENT, restored=restored)
    else:
        require(status == ('dry_run_succeeded' if preview else 'succeeded'), 'unexpected status')
        require(result['rollback'] == {'attempted': False, 'status': 'not_needed'} and
                result['rollback']['attempted'] is False and
                any(c['name'] == 'deploy-runner' for c in result['checks']) and
                all(c['status'] == 'passed' for c in result['checks']), 'checks failed')
        if not preview:
            require(result['previous_sha'] == CURRENT, 'wrong previous')
            verify_processes(result, TARGET)
    return status


def reconcile(mode):
    from release_evidence import collect
    require(mode in ('preview', 'formal'), 'mode')
    intent = json.loads((WINDOW / mode).read_bytes())
    rid = intent['request_id']
    require(re.fullmatch(r'deploy-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{7,40}', rid), 'id')
    require(intent['runner'] == RUNNER_DIGEST, 'runner drift')
    name = rid + '.json'
    require(not os.path.lexists(STATE / 'recovery/hold'), 'recovery hold')
    for queue in ('claimed', 'pending'):
        require(not any((STATE / 'requests' / queue).iterdir()), 'unfinished claim')
    result = json.loads((STATE / 'results' / name).read_bytes())
    archive = 'failed' if result['status'] == 'rolled_back' else 'processed'
    raw = (STATE / 'requests' / archive / name).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == intent['request_sha256'], 'claim drift')
    request = verified(json.loads(raw), 'request')
    require(request['request_id'] == rid and request['dry_run'] is (mode == 'preview'), 'intent')
    status = check_receipt(request, result)
    current, prior = (TARGET, CURRENT) if status == 'succeeded' else (CURRENT, PREVIOUS)
    lineage(current, prior)
    live = collect(ROOT, current, 0)
    if mode == 'preview':
        baseline = json.loads((WINDOW / 'opened').read_bytes())['baseline']
        require(json.loads(json.dumps(live)) == baseline, 'preview restarted services')
    else:
        check, = [c for c in result['checks'] if c['name'] == 'release-processes']
        require(json.loads(check['detail'])['processes'] == json.loads(json.dumps(live['processes'])),
                'process changed after receipt')
    return dict(intent, status=status, actual=current)


def control(*args):
    import subprocess
    subprocess.run(['systemctl', *args], timeout=30, check=True)


def prepare():
    from release_evidence import collect
    lineage(CURRENT, PREVIOUS)
    require(not os.path.lexists(ROOT / TARGET) and not os.path.lexists(GUARD), 'existing takeover')
    require(not os.path.lexists(STATE / 'recovery/hold'), 'recovery hold')
    require(prop(TIMER, 'ActiveState') == 'active' and prop(TIMER, 'UnitFileState') == 'enabled'
            and prop(SERVICE, 'ActiveState') == 'inactive', 'poller baseline')
    require(hashlib.sha256((WINDOW / 'build.zip').read_bytes()).hexdigest() == ZIP_DIGEST, 'archive')
    baseline = collect(ROOT, CURRENT, 0)
    record_once(WINDOW / 'paused', {'target': TARGET})
    GUARD.parent.mkdir(exist_ok=True, mode=0o755)
    with GUARD.open('x') as out:
        out.write(CONDITION)
        out.flush()
        os.fsync(out.fileno())
    control('daemon-reload')
    control('stop', TIMER)
    isolated()
    record_once(WINDOW / 'opened', {'time': datetime.now(timezone.utc).isoformat(), 'baseline': baseline})


def accept(mode):
    isolated()
    proof = reconcile(mode)
    rid = proof['request_id']
    manifest = json.loads((ROOT / TARGET / 'manifest.json').read_bytes())
    require(manifest['request_id'] == rid and manifest['dry_run'] is (mode == 'preview'), 'manifest')
    if mode == 'preview':
        lineage(CURRENT, PREVIOUS)
        rename_exclusive(ROOT / TARGET, ROOT / ('.preview-' + rid))
    record_once(WINDOW / (mode + '.ok'), dict(proof, accepted_at=datetime.now(timezone.utc).isoformat()))
    return proof


def before_dispatch():
    from release_evidence import collect
    require(not any(os.path.lexists(WINDOW / key) for key in
                    ('armed', 'preview', 'preview.ok', 'formal', 'formal.ok')),
            'dispatch may have started')
    require(not os.path.lexists(ROOT / TARGET) and not os.path.lexists(STATE / 'recovery/hold'),
            'unexpected candidate or hold')
    lineage(CURRENT, PREVIOUS)
    opened = json.loads((WINDOW / 'opened').read_bytes())
    require(json.loads(json.dumps(collect(ROOT, CURRENT, 0))) == opened['baseline'], 'baseline drift')
    return opened['time']


def finish(abort=False):
    closed = WINDOW / 'closed'
    resuming = os.path.lexists(closed)
    if not resuming:
        isolated()
    else:
        require(prop(SERVICE, 'ActiveState') == 'inactive' and
                prop(TIMER, 'ActiveState') in ('inactive', 'failed'), 'poller not stopped')
    require(prop(TIMER, 'UnitFileState') == 'enabled', 'timer configuration drift')
    if abort:
        proof = dict(status='not_dispatched', opened=before_dispatch(), actual=CURRENT)
    else:
        proof = reconcile('formal')
        accepted = json.loads((WINDOW / 'formal.ok').read_bytes())
        require(all(accepted[k] == v for k, v in proof.items()), 'formal drift')
    if resuming:
        require(json.loads(closed.read_bytes()) == proof and not os.path.lexists(WINDOW / 'resumed'),
                'closure drift or already resumed')
    else:
        record_once(closed, proof)
    if os.path.lexists(GUARD):
        require(GUARD.resolve(strict=True) == GUARD and GUARD.read_text() == CONDITION, 'unexpected guard')
        GUARD.unlink()
    control('daemon-reload')
    require(str(GUARD) not in prop(SERVICE, 'DropInPaths').split(), 'guard still active')
    control('start', TIMER)
    require(prop(TIMER, 'ActiveState') == 'active', 'timer inactive')
    record_once(WINDOW / 'resumed', proof)


def lifecycle(action):
    import fcntl
    from contextlib import ExitStack
    require(os.geteuid() == 0 and WINDOW.resolve(strict=True) == WINDOW and
            WINDOW.stat().st_uid == 0 and WINDOW.stat().st_mode & 0o077 == 0, 'private state required')
    with ExitStack() as stack:
        for name in ('poller.lock', 'deploy.lock'):
            lock = stack.enter_context((STATE / name).open('a'))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for queue in ('claimed', 'pending'):
            require(not any((STATE / 'requests' / queue).iterdir()), 'unfinished request')
        require(prop(CONSUMER, 'ActiveState') in ('inactive', 'failed'), 'consumer active')
        if action == 'prepare':
            prepare()
        elif action == 'arm-preview':
            isolated()
            opened = stamp(before_dispatch())
            now = datetime.now(timezone.utc)
            require(0 <= (now - opened).total_seconds() < 3600, 'stale window')
            record_once(WINDOW / 'armed', dict(time=now.isoformat(), target=TARGET))
        elif action in ('finish', 'abort-before-dispatch'):
            finish(abort=action == 'abort-before-dispatch')
        elif action in ('accept-preview', 'accept-formal'):
            print(json.dumps(accept(action.split('-')[1])))
        else:
            raise ValueError('unknown lifecycle command')


if __name__ == '__main__':
    import sys
    if len(sys.argv) == 2 and sys.argv[1] in ('prepare', 'arm-preview', 'abort-before-dispatch', 'accept-preview', 'accept-formal', 'finish'):
        lifecycle(sys.argv[1])
    elif len(sys.argv) == 4 and sys.argv[1] == 'authorize':
        authorize(*sys.argv[2:])
    elif len(sys.argv) == 3 and sys.argv[1] == 'reconcile':
        print(json.dumps(reconcile(sys.argv[2])))
    else:
        raise SystemExit('invalid command')
