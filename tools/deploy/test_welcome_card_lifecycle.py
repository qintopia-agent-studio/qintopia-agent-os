#!/usr/bin/env python3
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch


REPO = Path(__file__).resolve().parents[2]
SERVICE = "qintopia-welcome-card.service"
UNIT_PATH = "/etc/systemd/system/" + SERVICE
SHA = "a" * 40
CONFIG_DIR = "/etc/qintopia/welcome-card"
spec = importlib.util.spec_from_file_location(
    "welcome_card_lifecycle", REPO / "deploy/runner/welcome-card-lifecycle.py"
)
if spec is None or spec.loader is None:
    raise RuntimeError("cannot import the welcome card lifecycle")
lifecycle = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = lifecycle
spec.loader.exec_module(lifecycle)


class SimulatedSystemd:
    def __init__(self, unit):
        self.unit = unit
        self.loaded = False
        self.active = False
        self.enabled = False
        self.commands = []
        self.fail_once = None

    def properties(self):
        return {
            "LoadState": "loaded" if self.loaded else "not-found",
            "ActiveState": "active" if self.active else "inactive",
            "FragmentPath": UNIT_PATH if self.loaded else "",
            "DropInPaths": "",
            "UnitFileState": ("enabled" if self.enabled else "disabled") if self.loaded else "",
            "MainPID": "123" if self.active else "0",
        }

    def command(self, verb):
        self.commands.append(verb)
        if self.fail_once == verb:
            self.fail_once = None
            raise RuntimeError("simulated systemd failure")
        if verb == "daemon-reload":
            self.loaded = self.unit.is_file()
        elif verb == "start":
            if not self.loaded:
                raise AssertionError("start before loading unit")
            self.active = True
        elif verb == "stop":
            self.active = False
        elif verb == "enable":
            self.enabled = True
        elif verb == "disable":
            self.enabled = False
        else:
            raise AssertionError(f"unexpected systemd command: {verb}")


class HostFixture(unittest.TestCase):
    def setUp(self):
        self.addCleanup(os.umask, os.umask(0o022))
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.unit = self.root / UNIT_PATH.removeprefix("/")
        self.unit.parent.mkdir(parents=True)
        self.state = self.root / "var/lib/qintopia-agent-os-deploy"
        self.state.mkdir(parents=True, mode=0o700)
        self.releases = self.root / "home/ubuntu/qintopia-agent-os-releases"
        self.releases.mkdir(parents=True)
        self.stage_release(SHA)
        self.private = self.root / CONFIG_DIR.removeprefix("/")
        self.private.mkdir(parents=True, mode=0o700)
        self.write_config("host.json", {
            "socket": "/run/qintopia-welcome-card/service.sock",
            "spool_dir": "/var/lib/qintopia-welcome-card/spool",
            "grants_file": CONFIG_DIR + "/grants.json",
            "template_version": "simulation-v1",
            "sidecar_binary": "/opt/qintopia/welcome-card/release/sidecar/qintopia-message-sidecar",
            "ledger_environment": {
                "QINTOPIA_WELCOME_SHARED_ENABLE": "1",
                "QINTOPIA_WELCOME_DATABASE_URL": "postgresql://simulation@localhost/cards",
                "QINTOPIA_WELCOME_TENANT": "simulation",
                "QINTOPIA_WELCOME_RESOURCE_ALIAS": "simulation",
                "QINTOPIA_WELCOME_BINDING_ID": "00000000-0000-4000-a000-000000000001",
            },
            "adapters": {"feishu": {
                "base_token": "base",
                "table_id": "table",
                "card_field_id": "field",
                "historical_index": CONFIG_DIR + "/historical-index.json",
            }},
        })
        self.write_config("grants.json", {"profiles": {}})
        self.write_config("historical-index.json", {
            "version": 1,
            "resource_sha256": hashlib.sha256(b"base/table/field").hexdigest(),
            "records": {},
        })
        self.pending = self.root / "var/lib/qintopia-welcome-card/spool/pending.png"
        self.pending.parent.mkdir(parents=True, mode=0o700)
        self.pending.write_bytes(b"pending simulated card")
        self.systemd = SimulatedSystemd(self.unit)
        self.host = lifecycle.Lifecycle(self.root, owner_uid=os.geteuid(), systemd=self.systemd)
        for name, value in [
            ("account", (os.geteuid(), os.getegid())),
            ("verify_socket", None),
        ]:
            hook = patch.object(self.host, name, return_value=value)
            hook.start()
            self.addCleanup(hook.stop)

    def stage_release(self, sha):
        release = self.releases / sha

        def put(path, data, mode):
            full = release / path
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_bytes(data)
            full.chmod(mode)

        files = []
        for source in [
            "deploy/runner/welcome-card-lifecycle.py",
            "skills/resident-welcome-card/systemd/" + SERVICE,
            *["skills/resident-welcome-card/" + filename + ".py"
              for filename in ("welcome_host", "adapters", "renderer_v10", "profile_access", "service")],
            *["skills/pms-operations/" + filename + ".py"
              for filename in ("__init__", "application_intake", "production")],
        ]:
            data = (REPO / source).read_bytes()
            put(source, data, 0o444)
            files.append({"path": "payload/" + source, "sha256": hashlib.sha256(data).hexdigest()})
        binary = b"simulated sidecar from " + sha.encode()
        put("sidecar/qintopia-message-sidecar", binary, 0o755)
        manifests = {
            "manifest.json": {"release_sha": sha, "deploy_bundle_sha": sha, "runtime_sha": sha},
            "deploy-bundle/artifact-manifest.json": {"commit_sha": sha, "files": files},
            "sidecar/artifact-manifest.json": {"commit_sha": sha, "files": [
                {"path": "qintopia-message-sidecar", "sha256": hashlib.sha256(binary).hexdigest()}
            ]},
        }
        for path, manifest in manifests.items():
            put(path, json.dumps(manifest).encode("utf-8"), 0o444)
        current = self.releases / "current"
        current.unlink(missing_ok=True)
        current.symlink_to(sha)

    def write_config(self, name, data):
        path = self.private / name
        path.write_text(json.dumps(data), encoding="utf-8")
        path.chmod(0o600)

    def private_files(self):
        files = [*self.private.iterdir(), self.pending]
        return {p: (p.read_bytes(), p.stat().st_mode) for p in files}


class WelcomeCardLifecycleTest(HostFixture):
    def test_install_retry_and_rollback_preserve_private_state(self):
        before = self.private_files()
        self.host.run("install", SHA)
        self.assertTrue(self.systemd.active)
        self.assertTrue(self.systemd.enabled)
        unit = self.unit.read_bytes()
        self.assertIn(SHA.encode(), unit)
        self.assertIn(b"TemporaryFileSystem=/etc/qintopia:ro,mode=0755", unit.splitlines())
        self.assertIn(b"BindReadOnlyPaths=/etc/qintopia/welcome-card", unit.splitlines())
        self.assertIn(b"ProtectHome=true", unit)
        commands = self.systemd.commands.copy()
        self.host.run("install", SHA)
        self.assertEqual(self.unit.read_bytes(), unit)
        self.assertEqual(self.systemd.commands, commands)
        self.host.run("rollback", SHA)
        self.assertFalse(self.unit.exists())
        self.assertFalse(self.systemd.active)
        self.assertFalse(self.systemd.enabled)
        self.assertEqual(self.private_files(), before)
        self.assertEqual(self.systemd.commands.count("start"), 1)

    def test_unmanaged_existing_unit_is_preserved(self):
        original = b"[Unit]\nDescription=Unmanaged\n"
        self.unit.write_bytes(original)
        with self.assertRaises((RuntimeError, ValueError)):
            self.host.run("install", SHA)
        self.assertEqual(self.unit.read_bytes(), original)
        self.assertEqual(self.systemd.commands, [])

    def test_failed_install_is_recorded_and_can_retry_or_rollback(self):
        before = self.private_files()
        for failure in ("daemon-reload", "start", "enable", "socket"):
            for recovery in ("install", "rollback"):
                with self.subTest(failure=failure, recovery=recovery):
                    self.systemd.fail_once = failure
                    self.host.verify_socket.side_effect = (
                        RuntimeError("simulated missing socket") if failure == "socket" else None
                    )
                    with self.assertRaises((RuntimeError, ValueError)):
                        self.host.run("install", SHA)
                    receipt = self.state / "welcome-card-lifecycle.json"
                    self.assertEqual(json.loads(receipt.read_bytes())["phase"], "installing")
                    self.assertEqual(self.private_files(), before)
                    self.systemd.fail_once = None
                    self.host.verify_socket.side_effect = None
                    self.host.run(recovery, SHA)
                    if recovery == "install":
                        self.assertTrue(self.systemd.active and self.systemd.enabled)
                        self.assertEqual(json.loads(receipt.read_bytes())["phase"], "installed")
                        self.host.run("rollback", SHA)
                    self.assertEqual(json.loads(receipt.read_bytes())["phase"], "rolled_back")
                    self.assertFalse(self.unit.exists())
                    self.assertFalse(self.systemd.active or self.systemd.enabled)
                    self.assertEqual(self.private_files(), before)

    def test_active_grant_refuses_rollback_before_stopping_service(self):
        self.host.run("install", SHA)
        self.write_config("grants.json", {"profiles": {"anan": {"operators": []}}})
        before = self.private_files()
        commands = self.systemd.commands.copy()
        with self.assertRaises((RuntimeError, ValueError)):
            self.host.run("rollback", SHA)
        self.assertTrue(self.systemd.active)
        self.assertTrue(self.unit.is_file())
        self.assertEqual(self.systemd.commands, commands)
        self.assertEqual(self.private_files(), before)

    def test_interrupted_rollback_resumes_without_starting_the_service(self):
        before = self.private_files()
        for failure in ("stop", "disable", "daemon-reload"):
            with self.subTest(failure=failure):
                self.host.run("install", SHA)
                start_count = self.systemd.commands.count("start")
                self.systemd.fail_once = failure
                with self.assertRaises(RuntimeError):
                    self.host.run("rollback", SHA)
                receipt = self.state / "welcome-card-lifecycle.json"
                self.assertEqual(json.loads(receipt.read_bytes())["phase"], "rolling_back")
                with self.assertRaises(ValueError):
                    self.host.run("install", SHA)
                self.host.run("rollback", SHA)
                self.assertEqual(json.loads(receipt.read_bytes())["phase"], "rolled_back")
                self.assertFalse(self.unit.exists())
                self.assertFalse(self.systemd.active or self.systemd.enabled)
                self.assertEqual(self.systemd.commands.count("start"), start_count)
                self.assertEqual(self.private_files(), before)

    def test_service_manager_commands_only_address_the_card_service(self):
        def systemctl(args):
            if args == ["daemon-reload"]:
                self.systemd.command("daemon-reload")
            else:
                verb, target, *rest = args
                self.assertEqual(target, SERVICE)
                if verb == "show":
                    state = "".join(f"{k}={v}\n" for k, v in self.systemd.properties().items())
                    return SimpleNamespace(returncode=0, stdout=state)
                self.assertEqual(rest, [])
                self.assertIn(verb, ["enable", "start", "stop", "disable"])
                self.systemd.command(verb)
            return SimpleNamespace(returncode=0, stdout="")

        manager = lifecycle.Systemd()
        self.host.systemd = manager
        with patch.object(manager, "_call", side_effect=systemctl):
            self.host.run("install", SHA)
            self.host.run("rollback", SHA)
        self.assertIn("start", self.systemd.commands)
        self.assertIn("stop", self.systemd.commands)

    def test_new_release_can_withdraw_old_install_without_overwriting_it(self):
        self.host.run("install", SHA)
        previous = self.unit.read_bytes()
        next_sha = "b" * 40
        self.stage_release(next_sha)
        commands = self.systemd.commands.copy()
        with self.assertRaises(ValueError):
            self.host.run("install", next_sha)
        self.assertEqual(self.unit.read_bytes(), previous)
        self.assertEqual(self.systemd.commands, commands)
        self.host.run("rollback", next_sha)
        self.assertFalse(self.unit.exists())
        self.assertFalse(self.systemd.active or self.systemd.enabled)
        receipt = json.loads((self.state / "welcome-card-lifecycle.json").read_bytes())
        self.assertEqual((receipt["release"], receipt["phase"]), (SHA, "rolled_back"))

    def test_wrong_release_bytes_refused_before_install(self):
        source = self.releases / SHA / "skills/resident-welcome-card/service.py"
        source.chmod(0o644)
        source.write_bytes(b"# simulated altered module\n")
        with self.assertRaises(ValueError):
            self.host.run("install", SHA)
        self.assertFalse(self.unit.exists())
        self.assertFalse((self.state / "welcome-card-lifecycle.json").exists())
        self.assertEqual(self.systemd.commands, [])

    def test_service_uses_private_snapshot_of_verified_files(self):
        self.host.run("install", SHA)
        snapshot = self.state / "welcome-card-releases" / SHA
        expected_mount = (
            "BindReadOnlyPaths=/var/lib/qintopia-agent-os-deploy/welcome-card-releases/"
            + SHA + ":/opt/qintopia/welcome-card/release"
        )
        self.assertIn(expected_mount, self.unit.read_text().splitlines())
        for relative in ["skills/resident-welcome-card/welcome_host.py",
                         "skills/pms-operations/application_intake.py",
                         "sidecar/qintopia-message-sidecar"]:
            original = self.releases / SHA / relative
            staged = snapshot / relative
            self.assertFalse(staged.is_symlink())
            self.assertFalse(original.samefile(staged))
            self.assertEqual(staged.read_bytes(), original.read_bytes())
            self.assertFalse(staged.stat().st_mode & 0o022)
        self.host.run("rollback", SHA)
        self.assertFalse(snapshot.exists())


class LinuxSystemdSyntax(HostFixture):
    @unittest.skipUnless(sys.platform == "linux" and shutil.which("systemd-analyze"),
                         "systemd-analyze requires a prepared Linux host")
    def test_linux_systemd_accepts_the_installed_unit(self):
        self.host.run("install", SHA)
        result = subprocess.run(
            ["systemd-analyze", "--man=no", "verify", str(self.unit)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class LinuxHostSocket(HostFixture):
    @unittest.skipUnless(sys.platform == "linux" and hasattr(socket, "SO_PEERCRED"),
                         "Linux peer credentials required")
    def test_running_welcome_host_confirms_its_process_and_rejects_other_pid(self):
        self.host.run("install", SHA)
        package = self.state / "welcome-card-releases" / SHA / "skills/resident-welcome-card"
        with patch.object(sys, "path", [str(package), *sys.path]):
            import welcome_host
        socket_path = self.host.path(lifecycle.SOCKET)
        socket_path.parent.mkdir(parents=True, mode=0o750)
        self.assertEqual(socket_path.parent.stat().st_uid, os.geteuid())
        closed_host = welcome_host.WelcomeHost(self.private / "grants.json", None)
        with welcome_host.Server(socket_path, closed_host) as server:
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
            thread.start()
            try:
                # The real host handles the empty probe without database or channel access.
                probe = lifecycle.Lifecycle.verify_socket
                probe(self.host, {"MainPID": str(os.getpid())})
                with self.assertRaisesRegex(ValueError, "socket identity mismatch"):
                    probe(self.host, {"MainPID": str(os.getpid() + 1)})
            finally:
                server.shutdown()
                thread.join(timeout=2)
                self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
