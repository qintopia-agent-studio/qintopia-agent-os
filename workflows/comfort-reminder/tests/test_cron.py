import fcntl
import json
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import apply_cron

RELEASE = Path(__file__).resolve().parents[3]


class LocalCron(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.profile = Path(temporary.name).resolve()
        cron = self.profile / "cron"
        cron.mkdir()
        self.jobs = cron / "jobs.json"
        self.other = {
            "name": "existing",
            "id": "existing",
            "enabled": True,
            "last_run_at": "unchanged",
        }
        self.jobs.write_text(
            json.dumps({"schema_version": 1, "jobs": [self.other], "extra": 7})
        )
        self.jobs.chmod(0o600)

    def apply(self, action):
        return apply_cron.apply(self.profile, RELEASE, action)

    def read(self):
        data = json.loads(self.jobs.read_text())
        self.assertEqual(data["extra"], 7)
        self.assertEqual(data["jobs"][0], self.other)
        return data["jobs"]

    def test_install_enable_disable_restore_preserves_existing_jobs_and_runtime(self):
        initial = self.jobs.read_bytes()
        self.assertTrue(self.apply("install"))
        self.assertFalse(self.apply("install"))
        entry = self.read()[1]
        self.assertEqual(
            (entry["enabled"], entry["deliver"], entry["origin"]),
            (False, "local", None),
        )
        self.assertTrue(entry["no_agent"])
        wrapper = self.profile / "scripts" / apply_cron.SCRIPT
        self.assertEqual(stat.S_IMODE(wrapper.stat().st_mode), 0o700)
        self.assertTrue(self.apply("enable"))
        self.assertTrue(self.read()[1]["next_run_at"])
        with self.assertRaisesRegex(ValueError, "disable"):
            self.apply("remove")
        self.assertTrue(self.apply("disable"))
        self.assertTrue(self.apply("remove"))
        self.assertEqual(self.read(), [self.other])
        self.assertFalse(wrapper.exists())
        self.assertIn(initial, [p.read_bytes() for p in self.jobs.parent.glob("*.bak")])

    def test_conflicting_delivery_cannot_be_enabled(self):
        self.apply("install")
        data = json.loads(self.jobs.read_text())
        data["jobs"][1]["deliver"] = "origin"
        self.jobs.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "differs"):
            self.apply("enable")
        self.assertFalse(self.read()[1]["enabled"])
        with (self.jobs.parent / ".tick.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                self.apply("disable")

    def test_wrapper_refuses_non_erhua_profile_with_no_output(self):
        wrapper = RELEASE / "runtime/hermes/scripts" / apply_cron.SCRIPT
        run = subprocess.run(
            ["/bin/bash", str(wrapper)],
            env={"HERMES_HOME": str(self.profile)},
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual((run.stdout, run.stderr), (b"", b""))
