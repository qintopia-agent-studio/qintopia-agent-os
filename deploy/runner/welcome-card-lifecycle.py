"""Install or withdraw the initially closed welcome-card service from a fixed release."""

import argparse
import contextlib
import fcntl
import grp
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import time


UNIT = "qintopia-welcome-card.service"
RELEASES = Path("/home/ubuntu/qintopia-agent-os-releases")
MOUNT = Path("/opt/qintopia/welcome-card/release")
PRIVATE = Path("/etc/qintopia/welcome-card")
SOCKET = Path("/run/qintopia-welcome-card/service.sock")
SPOOL = Path("/var/lib/qintopia-welcome-card/spool")
UNIT_FILE = Path("/etc/systemd/system") / UNIT
TEMPLATE = "skills/resident-welcome-card/systemd/" + UNIT
HELPER = "deploy/runner/welcome-card-lifecycle.py"
BINARY = "sidecar/qintopia-message-sidecar"
STATE = Path("/var/lib/qintopia-agent-os-deploy")
SNAPSHOTS = STATE / "welcome-card-releases"
MODULES = {f"skills/resident-welcome-card/{name}.py" for name in
           ("welcome_host", "adapters", "renderer_v10", "profile_access", "service")}
MODULES.update({"skills/pms-operations/application_intake.py", "skills/pms-operations/production.py"})
SHA = re.compile(r"[0-9a-f]{40}")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def read_private_json(raw):
    def unique(pairs):
        values = dict(pairs)
        require(len(values) == len(pairs), "duplicate JSON property")
        return values

    result = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(result, dict), "JSON object required")
    return result


def safe_file(path, owners, modes, *, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid in owners and info.st_nlink == 1
                and stat.S_IMODE(info.st_mode) in modes and info.st_size <= limit,
                "unexpected file ownership, mode or size")
        raw = stream.read(limit + 1)
        require(len(raw) <= limit, "file size exceeded")
        return raw


def exists(path):
    return os.path.lexists(path)


def sync_directory(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write(path, value, mode):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".welcome-card-", delete=False) as temporary:
        staged = Path(temporary.name)
        try:
            temporary.write(value)
            temporary.flush()
            os.fchmod(temporary.fileno(), mode)
            os.fsync(temporary.fileno())
            os.replace(staged, path)
            sync_directory(path.parent)
        finally:
            staged.unlink(missing_ok=True)


class Systemd:
    def _call(self, args):
        return subprocess.run(["/usr/bin/systemctl", *args], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=90,
                              env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"})

    def properties(self):
        names = "LoadState,ActiveState,FragmentPath,DropInPaths,UnitFileState,MainPID"
        result = self._call(["show", UNIT, "--all", "--property=" + names])
        values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        require(result.returncode == 0 or (result.returncode == 4 and values.get("LoadState") == "not-found"),
                "systemd unit state unavailable")
        require(set(names.split(",")) <= values.keys(), "incomplete systemd unit state")
        return values

    def command(self, verb):
        args = [verb] if verb == "daemon-reload" else [verb, UNIT]
        require(self._call(args).returncode == 0, "systemd " + verb + " failed")


class Lifecycle:
    def __init__(self, root, *, owner_uid=0, systemd=None):
        self.root = Path(root)
        self.owner_uid = owner_uid
        self.systemd = systemd or Systemd()
        self.unit = self.path(UNIT_FILE)
        self.state = self.path(STATE)
        self.journal = self.state / "welcome-card-lifecycle.json"
        self.snapshots = self.path(SNAPSHOTS)
        self.files = {}

    def path(self, absolute):
        return self.root / Path(absolute).relative_to("/")

    def directories(self, path, *, owners=None, start=None):
        owners = {self.owner_uid} if owners is None else owners
        directory = start or self.root
        for part in path.relative_to(directory).parts:
            directory /= part
            info = directory.lstat()
            require(stat.S_ISDIR(info.st_mode) and info.st_uid in owners and not info.st_mode & 0o022,
                    "untrusted directory")

    def account(self):
        user = pwd.getpwnam("qintopia-welcome-card")
        group = grp.getgrnam("qintopia-welcome-card-clients")
        require(user.pw_uid > 0 and group.gr_gid > 0 and user.pw_uid != pwd.getpwnam("ubuntu").pw_uid
                and user.pw_shell in ("/sbin/nologin", "/usr/sbin/nologin", "/bin/false"),
                "dedicated service account and client group required")
        return user.pw_uid, group.gr_gid

    def verify_release(self, sha):
        releases = self.path(RELEASES)
        release = releases / sha
        # The release store lives in the provisioned ubuntu home. All entries from the
        # store down, including the current pointer, belong to the trusted publisher.
        for directory in (self.path("/home"), self.path("/home/ubuntu")):
            require(stat.S_ISDIR(directory.lstat().st_mode), "release ancestor changed")
        self.directories(release, start=releases.parent)
        current = releases / "current"
        current_info = current.lstat()
        require(stat.S_ISLNK(current_info.st_mode) and current_info.st_uid == self.owner_uid
                and os.readlink(current) in (sha, str(RELEASES / sha)),
                "release is not currently promoted")

        def read(relative, modes, limit=32 * 1024 * 1024):
            file = release / relative
            self.directories(file.parent, start=release)
            return safe_file(file, {self.owner_uid}, modes, limit=limit)

        manifest = read_private_json(read("manifest.json", {0o444}))
        bundle = read_private_json(read("deploy-bundle/artifact-manifest.json", {0o444}))
        sidecar = read_private_json(read("sidecar/artifact-manifest.json", {0o444}))
        require(manifest.get("release_sha") == sha and SHA.fullmatch(manifest["deploy_bundle_sha"])
                and SHA.fullmatch(manifest["runtime_sha"])
                and bundle.get("commit_sha") == manifest["deploy_bundle_sha"]
                and sidecar.get("commit_sha") == manifest["runtime_sha"], "artifact identity mismatch")
        entries = {entry["path"]: entry["sha256"] for entry in bundle["files"]}
        require(len(entries) == len(bundle["files"]), "duplicate artifact path")
        template = read(TEMPLATE, {0o444, 0o644})
        require(digest(template) == entries.get("payload/" + TEMPLATE)
                and digest(read(HELPER, {0o444, 0o644, 0o755})) == entries.get("payload/" + HELPER),
                "runner helper or unit digest mismatch")
        binaries = [entry for entry in sidecar["files"] if entry["path"] == "qintopia-message-sidecar"]
        require(len(binaries) == 1, "Sidecar artifact missing")
        self.files = {relative: entries["payload/" + relative] for relative in MODULES}
        self.files[BINARY] = binaries[0]["sha256"]
        require(all(re.fullmatch("[0-9a-f]{64}", value) for value in self.files.values()),
                "invalid runtime file digest")
        for relative, checksum in self.files.items():
            self.snapshot_file(release, relative, checksum)
        return template

    def snapshot_file(self, base, relative, expected, destination=None):
        path = base / relative
        self.directories(path.parent, start=base)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(fd)
            allowed = {0o755} if relative == BINARY else {0o444, 0o644, 0o755}
            require(stat.S_ISREG(info.st_mode) and info.st_uid == self.owner_uid and info.st_nlink == 1
                    and stat.S_IMODE(info.st_mode) in allowed, "untrusted runtime file")
            calculated = hashlib.sha256()
            for block in iter(lambda: source.read(1024 * 1024), b""):
                calculated.update(block)
                if destination is not None:
                    destination.write(block)
            require(calculated.hexdigest() == expected, "runtime file digest mismatch")

    def clean_snapshot(self, folder, *, remove):
        files = {Path(relative) for relative in MODULES | {BINARY, "snapshot.json"}}
        parents = {parent for file in files for parent in file.parents}
        self.directories(folder, start=self.snapshots)
        contents = list(folder.rglob("*"))
        for item in contents:
            relative = item.relative_to(folder)
            info = item.lstat()
            require(info.st_uid == self.owner_uid and not info.st_mode & 0o022
                    and ((stat.S_ISDIR(info.st_mode) and relative in parents)
                         or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and relative in files)),
                    "unmanaged file in runtime snapshot")
        if remove:
            for item in sorted(contents, key=lambda path: len(path.parts), reverse=True):
                if item.is_dir():
                    item.rmdir()
                else:
                    item.unlink()
            folder.rmdir()
            sync_directory(folder.parent)

    def verify_snapshot(self, target, sha, expected=None):
        self.clean_snapshot(target, remove=False)
        manifest = read_private_json(safe_file(target / "snapshot.json", {self.owner_uid}, {0o444}, limit=4096))
        files = manifest["files"]
        require(manifest.get("release") == sha and set(files) == MODULES | {BINARY}
                and (expected is None or files == expected), "runtime snapshot identity mismatch")
        for relative, checksum in files.items():
            self.snapshot_file(target, relative, checksum)

    def prepare_snapshot(self, sha):
        if not exists(self.snapshots):
            self.snapshots.mkdir(mode=0o700)
            sync_directory(self.state)
        self.directories(self.snapshots)
        require(stat.S_IMODE(self.snapshots.stat().st_mode) == 0o700, "snapshot store must be private")
        target = self.snapshots / sha
        if exists(target):
            self.verify_snapshot(target, sha, self.files)
            return
        # Fixed private staging is owned by the already-durable installing record.
        # A crash can leave partial bytes; no stage is mounted in a service.
        stage = self.snapshots / (".stage-" + sha)
        if exists(stage):
            self.clean_snapshot(stage, remove=True)
        stage.mkdir(mode=0o700)
        source = self.path(RELEASES / sha)
        for relative, checksum in sorted(self.files.items()):
            path = stage / relative
            path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
            with path.open("xb") as destination:
                self.snapshot_file(source, relative, checksum, destination)
                destination.flush()
                os.fchmod(destination.fileno(), 0o755 if relative == BINARY else 0o444)
                os.fsync(destination.fileno())
        record = json.dumps({"release": sha, "files": self.files}, sort_keys=True).encode()
        with (stage / "snapshot.json").open("xb") as receipt:
            receipt.write(record)
            receipt.flush()
            os.fchmod(receipt.fileno(), 0o444)
            os.fsync(receipt.fileno())
        for directory in [*stage.rglob("*"), stage]:
            if directory.is_dir():
                directory.chmod(0o755)
                sync_directory(directory)
        stage.rename(target)
        sync_directory(self.snapshots)

    def remove_snapshot(self, sha):
        if not exists(self.snapshots):
            return
        self.directories(self.snapshots)
        target = self.snapshots / sha
        stage = self.snapshots / (".stage-" + sha)
        if exists(target):
            require(not exists(stage), "conflicting snapshot stages")
            self.verify_snapshot(target, sha)
            target.rename(stage)
            sync_directory(self.snapshots)
        if exists(stage):
            self.clean_snapshot(stage, remove=True)

    def verify_closed_config(self, *, check_inputs=True):
        uid, _ = self.account()
        self.directories(self.path(PRIVATE), owners={self.owner_uid, uid})

        def private(name, limit=262144):
            return read_private_json(safe_file(self.path(PRIVATE) / name, {uid}, {0o400, 0o600}, limit=limit))

        config = private("host.json")
        require(config.get("grants_file") == str(PRIVATE / "grants.json")
                and private("grants.json") == {"profiles": {}}, "business grants must be closed")
        if not check_inputs:
            return
        require(config.get("socket") == str(SOCKET) and config.get("spool_dir") == str(SPOOL)
                and config.get("sidecar_binary") == str(MOUNT / BINARY), "service must use the fixed private bindings")
        env = config["ledger_environment"]
        require(env.get("QINTOPIA_WELCOME_SHARED_ENABLE") == "1" and all(
            isinstance(env.get("QINTOPIA_WELCOME_" + key), str) and env["QINTOPIA_WELCOME_" + key]
            for key in ("DATABASE_URL", "TENANT", "RESOURCE_ALIAS", "BINDING_ID")), "ledger binding incomplete")
        feishu = config["adapters"]["feishu"]
        require(feishu.get("historical_index") == str(PRIVATE / "historical-index.json"), "history index unbound")
        history = private("historical-index.json", 2 * 1024 * 1024)
        resource = "/".join(feishu[key] for key in ("base_token", "table_id", "card_field_id"))
        require(history.get("version") == 1 and history.get("resource_sha256") == digest(resource.encode())
                and isinstance(history.get("records"), dict), "historical resource mismatch")

    def verify_socket(self, properties):
        uid, gid = self.account()
        pid = int(properties["MainPID"])
        require(pid > 1, "missing service main process")
        path = self.path(SOCKET)
        deadline = time.monotonic() + 8
        while True:
            try:
                self.directories(path.parent, owners={self.owner_uid, uid})
                info = path.lstat()
                require(stat.S_ISSOCK(info.st_mode) and info.st_uid == uid and info.st_gid == gid
                        and stat.S_IMODE(info.st_mode) == 0o660, "unexpected welcome socket")
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                    client.settimeout(2)
                    client.connect(str(path))
                    peer = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                    require(peer == (pid, uid, gid), "welcome socket identity mismatch")
                    # An empty envelope exercises the host without any business request.
                    client.sendall(b"{}\n")
                    with client.makefile("rb") as stream:
                        require(read_private_json(stream.readline(1024)) == {"ok": False, "error": "invalid_envelope"},
                                "welcome socket returned an unexpected response")
                return
            except (FileNotFoundError, ConnectionRefusedError):
                if time.monotonic() >= deadline:
                    raise ValueError("welcome socket did not become ready") from None
                time.sleep(0.2)

    @contextlib.contextmanager
    def locked(self):
        self.directories(self.state)
        require(stat.S_IMODE(self.state.stat().st_mode) == 0o700, "runner state must be private")
        fd = os.open(self.state / "welcome-card-lifecycle.lock",
                     os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            info = os.fstat(fd)
            require(stat.S_ISREG(info.st_mode) and info.st_uid == self.owner_uid and info.st_nlink == 1
                    and stat.S_IMODE(info.st_mode) == 0o600, "invalid lifecycle lock")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        finally:
            os.close(fd)

    @staticmethod
    def absent(props):
        return (props.get("LoadState") == "not-found" and props.get("ActiveState") == "inactive"
                and not props.get("FragmentPath") and not props.get("DropInPaths")
                and props.get("UnitFileState") in ("", "not-found"))

    def owned(self, props):
        require(not props.get("DropInPaths") and props.get("LoadState") in ("loaded", "not-found")
                and props.get("FragmentPath") in ("", str(UNIT_FILE)), "foreign systemd configuration")

    def run(self, mode, sha):
        require(mode in ("install", "rollback") and SHA.fullmatch(sha), "invalid lifecycle request")
        with self.locked():
            template = self.verify_release(sha)
            self.verify_closed_config(check_inputs=mode == "install")
            self.directories(self.unit.parent)
            # Run the renderer's own dependency/font selection as the service account
            # inside its actual mount namespace before granting any caller access.
            contents = template.rstrip() + (
                f"\n\n[Service]\nBindReadOnlyPaths={SNAPSHOTS / sha}:{MOUNT}\n"
                'ExecStartPre=/usr/bin/python3 -I -B -c "import sys; '
                f"sys.path.insert(0, '{MOUNT}/skills/resident-welcome-card'); "
                'from renderer_v10 import find_font; find_font(30); find_font(42, True)"\n'
            ).encode()
            record = None
            if exists(self.journal):
                record = read_private_json(safe_file(self.journal, {self.owner_uid}, {0o600}, limit=4096))
                require(set(record) == {"release", "unit_sha256", "phase"}
                        and record["phase"] in ("installing", "installed", "rolling_back", "rolled_back"),
                        "invalid lifecycle journal")
                require(isinstance(record["release"], str) and SHA.fullmatch(record["release"])
                        and isinstance(record["unit_sha256"], str) and re.fullmatch("[0-9a-f]{64}", record["unit_sha256"]),
                        "invalid recorded release identity")
                if mode == "install" and record["phase"] != "rolled_back":
                    require(record["release"] == sha and record["unit_sha256"] == digest(contents),
                            "request conflicts with the recorded installation")

            def mark(phase):
                identity = record if mode == "rollback" else {"release": sha, "unit_sha256": digest(contents)}
                data = {"release": identity["release"], "unit_sha256": identity["unit_sha256"], "phase": phase}
                atomic_write(self.journal, json.dumps(data, sort_keys=True).encode() + b"\n", 0o600)

            managed = record is not None and record["phase"] != "rolled_back"
            if not managed:
                require(not exists(self.snapshots / sha) and not exists(self.snapshots / (".stage-" + sha)),
                        "unmanaged snapshot for this release")
            present = exists(self.unit)
            props = self.systemd.properties()
            if present:
                require(managed and digest(safe_file(self.unit, {self.owner_uid}, {0o644}, limit=65536)) == record["unit_sha256"],
                        "refusing to replace an unmanaged unit")
                self.owned(props)
            else:
                require(self.absent(props) or (managed and record["phase"] == "rolling_back"
                        and props.get("ActiveState") == "inactive"), "pre-existing systemd unit")
                self.owned(props)

            if mode == "install":
                require(not managed or record["phase"] != "rolling_back", "finish the interrupted rollback")
                if managed and record["phase"] == "installed":
                    require(present and props.get("UnitFileState") == "enabled"
                            and props.get("ActiveState") == "active", "installed unit drift")
                    self.prepare_snapshot(sha)
                    self.verify_socket(props)
                    return
                mark("installing")
                self.prepare_snapshot(sha)
                if not present:
                    atomic_write(self.unit, contents, 0o644)
                self.systemd.command("daemon-reload")
                props = self.systemd.properties()
                self.owned(props)
                require(props.get("FragmentPath") == str(UNIT_FILE) and props.get("LoadState") == "loaded",
                        "installed unit was not loaded")
                if props.get("UnitFileState") != "enabled":
                    self.systemd.command("enable")
                if props.get("ActiveState") != "active":
                    self.systemd.command("start")
                props = self.systemd.properties()
                self.owned(props)
                require(props.get("ActiveState") == "active" and props.get("UnitFileState") == "enabled",
                        "installed unit not active and enabled")
                self.verify_socket(props)
                mark("installed")
                return

            if not managed:
                require(not present and self.absent(props), "rollback baseline changed")
                return
            mark("rolling_back")
            if present:
                if props.get("ActiveState") not in ("inactive", "failed"):
                    self.systemd.command("stop")
                props = self.systemd.properties()
                if props.get("ActiveState") == "failed":
                    self.systemd.command("reset-failed")
                if props.get("UnitFileState") == "enabled":
                    self.systemd.command("disable")
                props = self.systemd.properties()
                self.owned(props)
                require(props.get("ActiveState") == "inactive" and props.get("UnitFileState") in
                        ("", "disabled", "not-found"), "unit is still active or enabled")
                self.unit.unlink()
                sync_directory(self.unit.parent)
            self.systemd.command("daemon-reload")
            require(self.absent(self.systemd.properties()) and not exists(self.unit), "rollback readback failed")
            self.remove_snapshot(record["release"])
            mark("rolled_back")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("install", "rollback"))
    parser.add_argument("release")
    args = parser.parse_args()
    try:
        require(os.geteuid() == 0 and SHA.fullmatch(args.release), "root and fixed release required")
        require(Path(__file__).resolve(strict=True) == RELEASES / args.release / HELPER,
                "helper must run from the selected release")
        Lifecycle("/").run(args.mode, args.release)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError, subprocess.SubprocessError):
        # Host configuration can contain private account and provider material.
        print("qintopia_runtime_one_shot_safe_failure=welcome_card_lifecycle_unconfirmed", file=sys.stderr)
        return 75
    print("welcome-card " + args.mode + " verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
