"""Run a real local process per version with a simulated task/receipt store."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from gateway_window import Deferred, rehearse
from unittest.mock import patch


class Lab:
    def __init__(self, root):
        self.home = root
        self.marker = None
        self.flags = (True, False)
        self.tick = 0
        self.busy = 1
        self.bad = set()
        self.record = False
        self.ledger = root / 'ledger'
        self.ledger.write_text('unconfirmed')
        self.binding = root / 'binding'
        self.binding.write_text('original')
        self.process = None
        for version in ('old', 'new'):
            (root / version).mkdir()
            (root / version / 'plugin.py').write_text('VERSION = '+repr(version))
        self.promote('old')

    def close(self):
        if self.process:
            self.process.communicate(timeout=5)

    def promote(self, version):
        self.close()
        (self.home / 'next').symlink_to(version)
        os.replace(self.home / 'next', self.home / 'current')
        if self.record and version == 'new':
            self.ledger.write_text('unconfirmed;two-area')
        cwd = self.home / ('old' if version in self.bad else version)
        self.process = subprocess.Popen([sys.executable, '-BS', '-c',
            'import json,plugin,os,sys; print(json.dumps([os.getpid(),plugin.__file__,plugin.VERSION]),flush=True); sys.stdin.read()'],
            cwd=cwd, env={}, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.pid, self.loaded, self.version = json.loads(self.process.stdout.readline())

    def current(self):
        return (self.home / 'current').resolve().name

    def ready(self, snapshot, version):
        return (self.process.poll() is None and self.pid == self.process.pid == snapshot['pid']
                and self.loaded == str(self.home / version / 'plugin.py') and self.version == version)

    def snapshot(self):
        return dict(pid=self.pid, updated_at=str(self.tick), active_agents=int(self.tick < self.busy),
                    gateway_state='draining' if self.marker else 'ready')

    def hold(self):
        (self.home / 'hold').touch(exist_ok=False)
        self.flags = (False, False)

    def tasks(self):
        return self.flags

    def fenced(self):
        return (self.home / 'hold').is_file() and not any(self.flags)

    def pending(self):
        return self.tick < self.busy

    def backup_and_verify(self):
        for f in [self.binding, self.ledger]:
            copy = f.with_suffix('.backup')
            copy.write_bytes(f.read_bytes())
            if copy.read_bytes() != f.read_bytes():
                raise Deferred('backup')

    def bindings_intact(self):
        return self.binding.read_bytes() == self.binding.with_suffix('.backup').read_bytes()

    def ledger_changed(self):
        return self.ledger.read_bytes() != self.ledger.with_suffix('.backup').read_bytes()

    def restore(self, flags):
        self.flags = flags
        (self.home / 'hold').unlink()

    def write_drain_request(self, **kwargs):
        self.marker = kwargs
        return kwargs

    def read_drain_request(self, **kwargs):
        return self.marker

    def clear_drain_request(self, **kwargs):
        self.marker = None
        return True

    def advance(self, seconds):
        self.tick += seconds


class Window(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.h = Lab(Path(folder.name).resolve())
        self.addCleanup(self.h.close)

    def switch(self):
        return rehearse(self.h, 'old', 'new', clock=lambda: self.h.tick, sleep=self.h.advance)

    def test_drain_and_load(self):
        self.assertEqual(self.switch(), 'verified')
        self.assertGreaterEqual(self.h.tick, 3)
        self.assertEqual(self.h.tasks(), (True, False))
        self.assertEqual(self.h.current(), 'new')

    def test_timeout(self):
        self.h.busy = 50
        with self.assertRaisesRegex(Deferred, 'timeout'):
            self.switch()
        self.assertEqual(self.h.current(), 'old')
        self.assertTrue(self.h.fenced())

    def test_wrong_plugin(self):
        self.h.bad.add('new')
        self.assertEqual(self.switch(), 'rolled_back')
        self.assertEqual(self.h.current(), 'old')

    def test_new_ledger_survives_rollback(self):
        self.h.bad.add('new')
        self.h.record = True
        with self.assertRaisesRegex(Deferred, 'ledger'):
            self.switch()
        self.assertTrue(self.h.fenced())
        self.assertEqual(self.h.ledger.read_text(), 'unconfirmed;two-area')

    def test_no_forced_recovery_after_unknown_ack(self):
        with patch.object(self.h, 'promote', side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                self.switch()
        self.assertEqual(self.h.current(), 'old')
        self.assertTrue(self.h.fenced())

    def test_failed_restore_retains_hold(self):
        self.h.bad.add('new')
        promote = self.h.promote
        def fail_old(version):
            if version == 'old':
                raise Deferred('old_start_failed')
            promote(version)
        with patch.object(self.h, 'promote', side_effect=fail_old):
            with self.assertRaisesRegex(Deferred, 'old_start_failed'):
                self.switch()
        self.assertTrue(self.h.fenced())


class LedgerWindow(unittest.TestCase):
    def setUp(self):
        import sqlite3
        from comfort_window import window
        # A shared CI host may have unrelated, non-inspectable same-UID processes.
        self.inventory = patch("comfort_window.processes", return_value=[])
        self.processes = self.inventory.start()
        self.addCleanup(self.inventory.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.base, self.target = 'a'*40, 'b'*40
        self.run_window = lambda action, confirm=None: window(action, self.base, self.target, self.home, confirm)
        self.root = self.home / 'qintopia-agent-os-releases'
        for ref in (self.base, self.target):
            (self.root / ref).mkdir(parents=True)
        self.current = self.root / 'current'
        self.current.symlink_to(self.base)
        self.path = self.home / '.local/state/qintopia-agentos/erhua-comfort/ledger.sqlite3'
        self.path.parent.mkdir(parents=True)
        db = sqlite3.connect(self.path)
        db.executescript("CREATE TABLE resident_attempts(status TEXT); INSERT INTO resident_attempts VALUES('accepted');")
        db.close()
        self.path.chmod(0o600)

    def switch(self, version):
        self.current.unlink()
        self.current.symlink_to(version)

    def test_fence_and_resume(self):
        def confirm(note):
            self.assertTrue(note.startswith('held:'))
            self.assertEqual(0o400, self.path.stat().st_mode & 0o777)
            # Even an owner reopening with restored permissions cannot reserve.
            subprocess.run([sys.executable, "-c", """
import sqlite3, sys, os
path = sys.argv[1]
os.chmod(path, 0o600)
try:
    db = sqlite3.connect(path, timeout=0)
    try:
        db.execute("INSERT INTO resident_attempts VALUES('unconfirmed')")
    except sqlite3.OperationalError as e:
        assert 'locked' in str(e), e
    else:
        raise AssertionError('writer admitted')
finally:
    os.chmod(path, 0o400)
""", str(self.path)], check=True, timeout=10)
            self.switch(self.target)
            return 'resume ' + self.target
        self.run_window('hold', confirm)
        self.assertEqual(0o600, self.path.stat().st_mode & 0o777)

    def test_rollback_after_new_writes(self):
        import sqlite3
        def promote(note):
            self.switch(self.target)
            return 'resume ' + self.target
        self.run_window('hold', promote)
        db = sqlite3.connect(self.path)
        db.executescript("INSERT INTO resident_attempts VALUES('accepted')")
        db.close()
        latest = self.path.read_bytes()
        def restore(note):
            self.assertTrue(note.startswith('rollback-held:'))
            self.switch(self.base)
            return 'rollback ' + self.base
        self.run_window('hold-rollback', restore)
        self.assertEqual(self.path.read_bytes(), latest)
        self.assertEqual(next(self.path.parent.glob('backup-hold-rollback-*')).read_bytes(), latest)
        self.assertEqual(len(list(self.path.parent.glob('backup-*'))), 2)

    def test_automatic_rollback(self):
        self.run_window('hold', lambda _: 'rollback ' + self.base)
        self.assertEqual(0o600, self.path.stat().st_mode & 0o777)

    def test_interrupt(self):
        with self.assertRaises(EOFError):
            self.run_window('hold', lambda _: self.fail_input())
        self.assertEqual(0o400, self.path.stat().st_mode & 0o777)

    def fail_input(self):
        raise EOFError

    def test_wrong_pointer(self):
        with self.assertRaisesRegex(RuntimeError, 'unexpected current'):
            self.run_window('hold', lambda _: 'resume ' + self.target)
        self.assertEqual(0o400, self.path.stat().st_mode & 0o777)

    def test_uncertain_send(self):
        import sqlite3
        db = sqlite3.connect(self.path)
        db.executescript("INSERT INTO resident_attempts VALUES('unconfirmed')")
        db.close()
        with self.assertRaisesRegex(RuntimeError, 'unconfirmed'):
            self.run_window('hold')
        self.assertEqual(0o400, self.path.stat().st_mode & 0o777)

    def test_drift(self):
        def change(note):
            self.switch(self.target)
            self.path.chmod(0o600)
            self.path.write_bytes(b'changed')
            self.path.chmod(0o400)
            return 'resume ' + self.target
        with self.assertRaisesRegex(RuntimeError, 'ledger changed'):
            self.run_window('hold', change)

    def test_sidecar(self):
        Path(str(self.path)+'-wal').touch()
        with self.assertRaisesRegex(RuntimeError, 'journal'):
            self.run_window('hold')

    def test_existing_descriptor(self):
        from comfort_window import idle
        with self.path.open('r+b') as writer:
            if sys.platform == "linux":
                self.processes.return_value = [Path("/proc/self")]
            else:
                (self.home / "fd").mkdir()
                (self.home / "fd" / str(writer.fileno())).symlink_to(self.path)
                self.processes.return_value = [self.home]
            with self.assertRaisesRegex(RuntimeError, "open ledger"):
                idle(self.path)

    def test_denial_before_confirmation_preserves_access(self):
        for scan in range(4):
            with self.subTest(scan=scan), patch('comfort_window.idle',
                    side_effect=[None]*scan+[PermissionError()]):
                with self.assertRaises(PermissionError):
                    self.run_window('hold')
                self.assertEqual(0o600, self.path.stat().st_mode & 0o777)

    def test_denial_after_confirmation_keeps_hold(self):
        def confirm(note):
            self.switch(self.target)
            self.processes.side_effect = PermissionError()
            return 'resume ' + self.target
        with self.assertRaises(PermissionError):
            self.run_window('hold', confirm)
        self.assertEqual(0o400, self.path.stat().st_mode & 0o777)

    def test_restricted_inventory(self):
        original = self.path.stat()
        self.processes.return_value = [Path('/proc/1234')]
        with patch.object(Path, 'stat', return_value=original), \
                patch.object(Path, 'iterdir', side_effect=PermissionError), \
                patch('subprocess.check_output') as read:
            # Exercise the actual fallback without invoking sudo on CI.
            from comfort_window import idle
            read.side_effect = ['2\n', f'{original.st_dev}:{original.st_ino}\n']
            with self.assertRaisesRegex(RuntimeError, 'open ledger'):
                idle(self.path)
            self.assertEqual(read.call_args.args[0], ['/usr/bin/sudo', '-n', '--',
                '/usr/bin/stat', '-Lc', '%d:%i', '--', '/proc/1234/fd/2'])
            read.side_effect = ['2\n', '0:0\n']
            idle(self.path)
            read.side_effect = ['2\n', '']
            with self.assertRaisesRegex(RuntimeError, 'incomplete'):
                idle(self.path)
            read.side_effect = subprocess.CalledProcessError(1, 'sudo')
            with self.assertRaises(subprocess.CalledProcessError):
                idle(self.path)

    def test_preflight_is_read_only(self):
        before = self.path.stat()
        self.assertIn('no hold', self.run_window('preflight'))
        self.assertEqual(before, self.path.stat())
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])


class Bootstrap(unittest.TestCase):
    def test_bundle_identity_and_contents(self):
        import hashlib
        import io
        import tarfile
        import zipfile
        from prepare_comfort_window import BUNDLE, ENTRY, REPO, prepare
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / 'window.pyz'
            source = Path(__file__).with_name('comfort_window.py').read_bytes()
            sha = 'c'*40
            def build(payload):
                name = BUNDLE + '.tar.gz'
                member = 'payload/' + ENTRY
                with tarfile.open(root/name, 'w:gz') as tar:
                    item = tarfile.TarInfo(member)
                    item.size = len(payload)
                    tar.addfile(item, io.BytesIO(payload))
                archive = (root/name).read_bytes()
                files = [dict(path=path, size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
                         for path, data in ((name, archive), (member, payload))]
                (root/'artifact-manifest.json').write_text(json.dumps(dict(schema_version=1,
                    artifact_name=BUNDLE, commit_sha=sha, repository=REPO, run_id='17', files=files)))
                (root/'SHA256SUMS').write_text(files[0]['sha256']+'  '+name+'\n')
            build(source)
            for ref, run in [('a'*40, '17'), (sha, '18')]:
                with self.assertRaises(ValueError):
                    prepare(root, ref, run, target)
            with patch('subprocess.check_output', return_value=source):
                (root/'SHA256SUMS').write_text('wrong')
                with self.assertRaisesRegex(ValueError, 'checksum'):
                    prepare(root, sha, '17', target)
                build(b'#'+source[1:])
                with self.assertRaisesRegex(ValueError, 'approved commit'):
                    prepare(root, sha, '17', target)
                self.assertFalse(target.exists())
                build(source)
                self.assertEqual(prepare(root, sha, '17', target),
                                 hashlib.sha256(target.read_bytes()).hexdigest())
                with zipfile.ZipFile(target) as app:
                    self.assertEqual(app.namelist(), ['__main__.py'])
                    self.assertEqual(app.read('__main__.py'), source)
                with self.assertRaises(FileExistsError):
                    prepare(root, sha, '17', target)
