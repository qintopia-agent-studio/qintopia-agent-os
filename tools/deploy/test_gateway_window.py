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
        self.run_window = lambda action: window(action, self.base, self.target, self.home)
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

    def test_fence_and_resume(self):
        import sqlite3
        self.assertTrue(self.run_window('hold').startswith('held:'))
        self.assertEqual(0o400, self.path.stat().st_mode & 0o777)
        if os.getuid():
            db = sqlite3.connect(self.path)
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    db.execute("INSERT INTO resident_attempts VALUES('unconfirmed')")
            finally:
                db.close()
        with self.assertRaises(RuntimeError):
            self.run_window('resume')
        self.current.unlink()
        self.current.symlink_to(self.target)
        self.run_window('resume')
        self.assertEqual(0o600, self.path.stat().st_mode & 0o777)

    def test_uncertain_send(self):
        import sqlite3
        db = sqlite3.connect(self.path)
        db.executescript("INSERT INTO resident_attempts VALUES('unconfirmed')")
        db.close()
        with self.assertRaisesRegex(RuntimeError, 'unconfirmed'):
            self.run_window('hold')
        self.assertEqual(0o400, self.path.stat().st_mode & 0o777)

    def test_drift(self):
        self.run_window('hold')
        self.current.unlink()
        self.current.symlink_to(self.target)
        self.path.chmod(0o600)
        self.path.write_bytes(b'changed')
        self.path.chmod(0o400)
        with self.assertRaisesRegex(RuntimeError, 'ledger changed'):
            self.run_window('resume')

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

    def test_inaccessible_descriptor_inventory_keeps_hold(self):
        self.processes.return_value = [self.home]
        with patch.object(Path, "iterdir", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.run_window("hold")
        self.assertEqual(0o400, self.path.stat().st_mode & 0o777)
