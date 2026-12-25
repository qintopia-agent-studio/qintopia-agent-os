"""Owner-operated first transition. Never sends, restarts or changes release pointers."""
from contextlib import closing
import hashlib
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import time


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def processes():
    return (p for p in Path("/proc").iterdir() if p.name.isdecimal())


def restricted_descriptors(process):
    directory = str(process / 'fd')
    require(re.fullmatch(r'/proc/[0-9]+/fd', directory), 'invalid proc path')

    def read(*args):
        return subprocess.check_output(
            ['/usr/bin/sudo', '-n', '--', *args], stdin=subprocess.DEVNULL,
            text=True, timeout=10, env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}
        ).splitlines()

    names = read('/usr/bin/ls', '-1', '--', directory)
    require(all(re.fullmatch('[0-9]+', name) for name in names), 'invalid descriptor')
    if not names:
        return []
    rows = read('/usr/bin/stat', '-Lc', '%d:%i', '--',
                *(directory + '/' + name for name in names))
    require(len(rows) == len(names) and all(re.fullmatch('[0-9]+:[0-9]+', row)
                                            for row in rows), 'incomplete inventory')
    return rows


def idle(path, *, owned=False):
    # An existing writable descriptor survives chmod. Check the worker account
    # after the fence, before reading SQLite without its journal.
    identity = path.stat()
    for process in processes():
        try:
            if (owned and process.name == str(os.getpid())) or process.stat().st_uid != os.getuid():
                continue
            for descriptor in (process / 'fd').iterdir():
                try:
                    require(not os.path.samestat(identity, descriptor.stat()), 'open ledger')
                except FileNotFoundError:
                    continue
        except PermissionError:
            require(f'{identity.st_dev}:{identity.st_ino}' not in restricted_descriptors(process),
                    'open ledger')
        except ProcessLookupError:
            continue
        except FileNotFoundError:
            continue
    for suffix in ('-journal', '-wal', '-shm'):
        require(not os.path.lexists(str(path) + suffix), 'journal present')


def digest(stream):
    stream.seek(0)
    result = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b''):
        result.update(block)
    return result.hexdigest()


def confirmation(receipt):
    print(receipt, flush=True)
    return input('After verification enter resume TARGET_SHA or rollback BASE_SHA: ')


def window(action, base, target, home, confirm=confirmation):
    require(action in ('preflight', 'hold', 'hold-rollback') and base != target and
            all(re.fullmatch('[a-f0-9]{40}', ref) for ref in (base, target)), 'invalid version')
    root = home / 'qintopia-agent-os-releases'
    current = root / 'current'
    start = target if action == 'hold-rollback' else base
    ledger = home / '.local/state/qintopia-agentos/erhua-comfort/ledger.sqlite3'
    backup = ledger.with_name(f'backup-{action}-{base}-{target}-{time.time_ns()}.sqlite3')

    def check(path, mode, version):
        info = path.lstat()
        require(path.resolve(strict=True) == path and stat.S_ISREG(info.st_mode)
                and info.st_uid == os.getuid() and info.st_nlink == 1
                and stat.S_IMODE(info.st_mode) == mode, 'unsafe file or unexpected mode')
        require(current.is_symlink() and current.resolve(strict=True) == root / version,
                'unexpected current')
        return info

    original = check(ledger, 0o600, start)
    idle(ledger)
    if action == 'preflight':
        return 'descriptor check passed; no hold acquired'
    # Closing another descriptor for this inode can drop SQLite's POSIX locks.
    # Keep one pinned stream for copying and hashing until after SQLite closes.
    with ledger.open('rb', buffering=0) as source:
        require(os.path.samestat(original, os.fstat(source.fileno())), 'ledger replaced')
        with closing(sqlite3.connect(ledger.as_uri()+'?mode=rw', uri=True,
                                     isolation_level=None, timeout=0)) as db:
            idle(ledger, owned=True)
            require(db.execute('PRAGMA journal_mode').fetchone() == ('delete',),
                    'unsupported journal mode')
            db.execute('BEGIN EXCLUSIVE')

            def verify(version, mode):
                require(db.in_transaction and os.path.samestat(
                    original, check(ledger, mode, version)), 'lost ledger isolation')
                idle(ledger, owned=True)

            verify(start, 0o600)
            with backup.open('xb') as dest:
                os.fchmod(dest.fileno(), 0o600)
                shutil.copyfileobj(source, dest)
                dest.flush()
                os.fsync(dest.fileno())
                os.fchmod(dest.fileno(), 0o400)
            check(backup, 0o400, start)
            with closing(sqlite3.connect(backup.as_uri()+'?mode=ro&immutable=1', uri=True)) as copy:
                require(copy.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'invalid backup')
                pending = copy.execute("SELECT 1 FROM resident_attempts WHERE status NOT IN ('accepted','rejected') OR status IS NULL LIMIT 1").fetchone()
            with backup.open('rb') as saved:
                fingerprint = digest(saved)
            require(fingerprint == digest(source), 'ledger changed')
            verify(start, 0o600)
            # All inventory checks must succeed before changing the owner's access.
            os.fchmod(source.fileno(), 0o400)
            require(not pending, 'unconfirmed attempts')
            prefix = 'held' if action == 'hold' else 'rollback-held'
            command = confirm(f'{prefix}:{base}:{target}:{int(time.time())}:{fingerprint}')
            if command == f'rollback {base}':
                end = base
            else:
                require(action == 'hold' and command == f'resume {target}', 'invalid acknowledgement')
                end = target
            check(backup, 0o400, end)
            with backup.open('rb') as saved:
                require(fingerprint == digest(saved) == digest(source), 'ledger changed')
            verify(end, 0o400)
            os.fchmod(source.fileno(), 0o600)
    return 'ledger writable; restore only previously enabled jobs'


if __name__ == '__main__':
    require(sys.platform == 'linux' and os.getuid() != 0 and Path('/proc/self/fd').is_dir(),
            'run as the Linux worker account')
    os.umask(0o077)
    print(window(*sys.argv[1:], home=Path.home().resolve()))
