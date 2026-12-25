"""Owner-operated first transition. Never sends, restarts or changes release pointers."""
from contextlib import closing
import hashlib
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import sys
import time


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def processes():
    return Path("/proc").glob("[0-9]*")


def idle(path):
    # An existing writable descriptor survives chmod. Check the worker account
    # after the fence, before reading SQLite without its journal.
    identity = path.stat()
    for process in processes():
        try:
            if process.stat().st_uid != os.getuid():
                continue
            for descriptor in (process / 'fd').iterdir():
                try:
                    require(not os.path.samestat(identity, descriptor.stat()), 'open ledger')
                except FileNotFoundError:
                    continue
        except ProcessLookupError:
            continue
        except FileNotFoundError:
            continue
    for suffix in ('-journal', '-wal', '-shm'):
        require(not os.path.lexists(str(path) + suffix), 'journal present')


def digest(path):
    with path.open('rb') as stream:
        result = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
        return result.hexdigest()


def window(action, base, target, home):
    require(action in ('hold', 'resume') and base != target and
            all(re.fullmatch('[a-f0-9]{40}', ref) for ref in (base, target)), 'invalid version')
    root = home / 'qintopia-agent-os-releases'
    current = root / 'current'
    expected = root / (base if action == 'hold' else target)
    ledger = home / '.local/state/qintopia-agentos/erhua-comfort/ledger.sqlite3'
    backup = ledger.with_name(f'backup-{base}-{target}.sqlite3')

    def check(path, mode):
        info = path.lstat()
        require(path.resolve(strict=True) == path and stat.S_ISREG(info.st_mode)
                and info.st_uid == os.getuid() and info.st_nlink == 1
                and stat.S_IMODE(info.st_mode) == mode, 'unsafe file or unexpected mode')
        require(current.is_symlink() and current.resolve(strict=True) == expected,
                'unexpected current')

    if action == 'hold':
        check(ledger, 0o600)
        require(not os.path.lexists(backup), 'previous window exists')
        ledger.chmod(0o400)
    check(ledger, 0o400)
    idle(ledger)
    if action == 'hold':
        with ledger.open('rb') as source, backup.open('xb') as dest:
            shutil.copyfileobj(source, dest)
            dest.flush()
            os.fsync(dest.fileno())
        backup.chmod(0o400)
    check(backup, 0o400)
    with closing(sqlite3.connect(backup.as_uri()+'?mode=ro&immutable=1', uri=True)) as db:
        require(db.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'invalid backup')
        require(not db.execute("SELECT 1 FROM resident_attempts WHERE status NOT IN ('accepted','rejected') OR status IS NULL LIMIT 1").fetchone(),
                'unconfirmed attempts')
    fingerprint = digest(backup)
    idle(ledger)
    require(fingerprint == digest(ledger), 'ledger changed')
    check(ledger, 0o400)
    if action == 'hold':
        return f'held:{base}:{target}:{int(time.time())}:{fingerprint}'
    ledger.chmod(0o600)
    return 'ledger writable; restore only previously enabled jobs'


if __name__ == '__main__':
    require(sys.platform == 'linux' and os.getuid() != 0 and Path('/proc/self/fd').is_dir(),
            'run as the Linux worker account')
    os.umask(0o077)
    print(window(*sys.argv[1:], home=Path.home().resolve()))
