"""Fixed-audience event → one native Anan cron job (never run/tick/send)."""
import json
import logging
import os
import pwd
import re
import signal
import socket
import stat
import struct
import subprocess
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import binding
import state
from fireplace_notice import ENDPOINT, ROOT

PROFILE = binding.HOME / '.hermes/profiles/anan'
SCRIPT = PROFILE / 'scripts' / binding.WRAPPER
TEMPLATES = Path(__file__).resolve().parents[2] / 'skills/qintopia-tuya-sensors/references/alarm-messages.json'


def permitted(db, row, proof, now):
    if row['expires'] <= now or (row['kind'] == 'drill' and state.danger(db)):
        return False
    return bool(db.execute(f"""SELECT 1 FROM mounts WHERE profile='anan' AND generation=?
        AND binding=? AND {state.ELIGIBLE}""", (row['generation'], proof, row['reported_at'], now)).fetchone())


def create_next(db):
    row = db.execute("SELECT * FROM anan_once WHERE phase='ready' ORDER BY received_at,rowid LIMIT 1").fetchone()
    if not row:
        return False
    token = row['token']
    cwd = ROOT / token
    with state.profile_fence(db, 'anan'):
        try:
            proof, _, target = binding.resolve('anan', state.now_ms())
        except binding.Unavailable:
            proof = target = None
        with state.transaction(db):
            now = state.now_ms()
            if not permitted(db, row, proof, now):
                db.execute("UPDATE anan_once SET phase='suppressed' WHERE token=? AND phase='ready'", (token,))
                return True
            if not db.execute("UPDATE anan_once SET phase='creating',create_at=? WHERE token=? AND phase='ready'", (now, token)).rowcount:
                return True
        # Intent is durable BEFORE any external process. Never retry it after a crash.
        phase, identity = 'unknown', None
        try:
            cwd.mkdir(mode=0o711)
            cwd.chmod(0o711)
            instant = datetime.now(timezone.utc).isoformat()
            child = subprocess.Popen(['/usr/local/bin/hermes', '-p', 'anan', 'cron', 'create', instant,
                '--name', 'fireplace-' + token, '--repeat', '1', '--deliver', target, '--failure-deliver', 'local',
                '--script', binding.WRAPPER, '--no-agent', '--workdir', str(cwd)], stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=binding.HOME, start_new_session=True,
                env={'HOME': str(binding.HOME), 'PATH': '/usr/local/bin:/usr/bin:/bin', 'NO_COLOR': '1'})
        except OSError:
            child = None
    if child is not None:
        # Popen.__exit__ waits without a deadline; do not use it in this worker.
        try:
            out, _ = child.communicate(timeout=24)
            ids = re.findall(rb'^Created job: ([a-zA-Z0-9_-]{1,128})\s*$', out, re.M)
            if child.returncode == 0 and len(ids) == 1:
                phase, identity = 'created', ids[0].decode('ascii')
        except (OSError, subprocess.TimeoutExpired):
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except OSError as exc:
                logging.warning('anan cron cleanup signal failed: %s', type(exc).__name__)
            try:
                child.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                logging.warning('anan cron cleanup not confirmed; not retrying this ticket')
        finally:
            child.stdout.close()
    db.execute("""UPDATE anan_once SET phase=CASE WHEN phase='creating' THEN ? ELSE phase END,
               job_id=COALESCE(job_id,?) WHERE token=?""", (phase, identity, token))
    logging.info('anan cron create push=%s outcome=%s', row['push_id'], phase)
    return True


def native_job(row, target):
    # Check the declaration actually bound to this ticket, not a display-name lookup.
    token = row['token']
    jobs = json.loads((PROFILE / 'cron/jobs.json').read_bytes())['jobs']
    match = [j for j in jobs if j.get('workdir') == str(ROOT / token)]
    if len(match) != 1:
        return None
    job, = match
    identifier = job.get('id')
    if not (isinstance(identifier, str) and re.fullmatch('[A-Za-z0-9_-]{1,128}', identifier)
            and row['job_id'] in (None, identifier) and job.get('name') == 'fireplace-' + token
            and job.get('deliver') == target and job.get('failure_deliver') == 'local'
            and job.get('no_agent') is True and job.get('script') in (binding.WRAPPER, str(SCRIPT))
            and job.get('schedule', {}).get('kind') == 'once' and job.get('repeat', {}).get('times') == 1):
        return None
    return identifier


def content(row, templates):
    if row['kind'] == 'drill':
        return '测试｜非警报\n一楼壁炉区报警器自检成功。本条仅验证通知通道，不是现场安全确认。'
    hazard = {1:'烟雾', 2:'一氧化碳', 3:'烟雾和一氧化碳'}[row['hazards']]
    at = datetime.fromtimestamp(row['reported_at']/1000, ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M:%S')
    return f"🚨 一楼壁炉区｜设备于 {at}（北京时间）上报{hazard}报警。\n\n{templates[hazard]}\n\n{templates['当班同事']}"


def release(db, token, templates, conn):
    row = db.execute('SELECT * FROM anan_once WHERE token=?', (token,)).fetchone()
    if not row or row['phase'] not in ('creating', 'created', 'unknown'):
        return
    with state.profile_fence(db, 'anan'):
        proof, _, target = binding.resolve('anan', state.now_ms())
        identity = native_job(row, target)
        if not identity:
            return
        with state.transaction(db):
            now = state.now_ms()
            if not permitted(db, row, proof, now):
                return
            if not db.execute("""UPDATE anan_once SET phase='released',released_at=?,job_id=?
                WHERE token=? AND phase IN ('creating','created','unknown') AND released_at IS NULL""",
                (now, identity, token)).rowcount:
                return
            text = content(row, templates).encode()
        # The commit precedes handing off ANY bytes. Lost acknowledgment is final.
        conn.sendall(text)
        logging.info('anan cron handed template to Hermes push=%s', row['push_id'])


def serve(path=state.DATABASE):
    meta = ROOT.lstat()
    if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_mode & 0o022 or ROOT.resolve() != ROOT:
        raise ValueError('ticket directory must be owned by the sender and not writable by others')
    peer = pwd.getpwnam('ubuntu').pw_uid
    templates = json.loads(TEMPLATES.read_bytes())
    stopped = threading.Event()
    with (closing(state.connect(path)) as db, state.profile_fence(db, 'anan', worker=True),
          socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener):
        state.initialize(db, state.now_ms())
        listener.bind(ENDPOINT)
        listener.listen(8)
        listener.settimeout(0.5)

        def accept():
            with closing(state.connect(path)) as reader:
                while not stopped.is_set():
                    try:
                        conn, _ = listener.accept()
                    except TimeoutError:
                        continue
                    with conn:
                        try:
                            conn.settimeout(1)
                            _, uid, _ = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                            if uid != peer:
                                continue
                            with conn.makefile('rb') as stream:
                                raw = stream.read(33)
                            if re.fullmatch(b'[a-f0-9]{32}', raw):
                                release(reader, raw.decode(), templates, conn)
                        except Exception as err:
                            logging.warning('anan ticket refused: %s', type(err).__name__)

        endpoint = threading.Thread(target=accept, name='anan-once-script')
        endpoint.start()
        try:
            while endpoint.is_alive():
                if not create_next(db):
                    stopped.wait(0.05)
            raise RuntimeError('Anan script endpoint stopped')
        finally:
            stopped.set()
            endpoint.join()
