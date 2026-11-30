import fcntl
import json
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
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

    def test_native_store_keeps_other_jobs_and_refreshes_timestamp_only_on_change(self):
        original = {"jobs": [self.other], "updated_at": "2000-01-01T00:00:00+08:00"}
        self.jobs.write_text(json.dumps(original))
        self.assertTrue(self.apply("install"))
        installed = json.loads(self.jobs.read_bytes())
        self.assertEqual(set(installed), set(original))
        self.assertGreater(
            datetime.fromisoformat(installed["updated_at"]),
            datetime.fromisoformat(original["updated_at"]),
        )
        self.assertEqual(installed["jobs"][0], self.other)
        self.assertFalse(installed["jobs"][1]["enabled"])
        paused = self.jobs.read_bytes()
        self.assertFalse(self.apply("install"))
        self.assertEqual(self.jobs.read_bytes(), paused)
        self.assertTrue(self.apply("enable"))
        self.assertTrue(json.loads(self.jobs.read_bytes())["jobs"][1]["enabled"])
        self.assertTrue(self.apply("disable"))
        self.assertTrue(self.apply("remove"))
        self.assertEqual(json.loads(self.jobs.read_bytes())["jobs"], [self.other])

    def test_invalid_stores_leave_declarations_and_wrapper_unmodified(self):
        for invalid in (
            [],
            {"schema_version": 2, "jobs": []},
            {"schema_version": True, "jobs": []},
            {"jobs": {}},
            {"jobs": [None]},
        ):
            with self.subTest(store=invalid):
                original = json.dumps(invalid).encode()
                self.jobs.write_bytes(original)
                with self.assertRaisesRegex(ValueError, "unsupported Hermes job store"):
                    self.apply("install")
                self.assertEqual(self.jobs.read_bytes(), original)
                self.assertFalse((self.profile / "scripts" / apply_cron.SCRIPT).exists())

    def test_conflicting_delivery_cannot_be_enabled(self):
        self.apply("install")
        data = json.loads(self.jobs.read_text())
        data["jobs"][1]["deliver"] = "origin"
        self.jobs.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "differs"):
            self.apply("enable")
        self.assertFalse(self.read()[1]["enabled"])
        data["jobs"][1].update(deliver="local", failure_deliver="origin")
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
