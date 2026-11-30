"""Install or roll back only Erhua's local-output comfort job on a reviewed release."""

import argparse
import fcntl
import json
import os
import secrets
import stat
import subprocess
import tempfile
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path

RELEASE = Path("/home/ubuntu/qintopia-agent-os-releases/current")
PROFILE = Path("/home/ubuntu/.hermes/profiles/erhua")
SCRIPT = "qintopia_erhua_comfort_reminder.sh"


def regular(path, *, private=False):
    meta = path.lstat()
    if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
        raise ValueError(f"expected a regular, single-link file: {path.name}")
    if private and (meta.st_uid != os.geteuid() or meta.st_mode & 0o077):
        raise ValueError(
            f"expected a private file owned by the profile operator: {path.name}"
        )
    return path.read_bytes()


def replace(path, data, mode):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".comfort-")
    try:
        with os.fdopen(fd, "wb") as tmp:
            os.fchmod(tmp.fileno(), mode)
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def next_fire():
    now = datetime.now(timezone.utc)
    minute = now.replace(second=0, microsecond=0)
    return (minute + timedelta(minutes=(2 - minute.minute) % 15 + 1)).isoformat()


def apply(profile, release, action):
    template = json.loads(
        regular(release / "runtime/hermes/cron/erhua/comfort-reminder.job.json")
    )
    source = regular(release / "runtime/hermes/scripts" / SCRIPT)
    if (
        template["deliver"] != "local"
        or template.get("origin") is not None
        or template["no_agent"] is not True
    ):
        raise ValueError("expected a local-only script job")
    if template["script"] != SCRIPT or template["enabled"] is not False:
        raise ValueError("unexpected script or enabled template")
    cron = profile / "cron"
    scripts = profile / "scripts"
    if (
        profile.resolve() != profile
        or cron.resolve() != cron
        or scripts.resolve() != scripts
    ):
        raise ValueError("profile, cron and scripts must have real directory paths")
    if profile.stat().st_uid != os.geteuid():
        raise ValueError("run as the Erhua profile owner")
    scripts.mkdir(mode=0o700, exist_ok=True)
    wrapper = scripts / SCRIPT
    jobs_file = cron / "jobs.json"
    with ExitStack() as stack:
        # Same lock order as the scheduler: tick before jobs. Refuse a busy tick
        # rather than holding a lock across a model request.
        for name in (".tick.lock", ".jobs.lock"):
            fd = os.open(cron / name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            lock = stack.enter_context(os.fdopen(fd, "r+b"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        before = regular(jobs_file, private=True)
        document = json.loads(before)
        if not isinstance(document, dict):
            raise ValueError("unsupported Hermes job store")
        jobs = document.get("jobs")
        # Hermes writes {"jobs": [...], "updated_at": ...} without a version.
        version = document.get("schema_version", 1)
        if type(version) is not int or version != 1 or not isinstance(jobs, list):
            raise ValueError("unsupported Hermes job store")
        if not all(isinstance(job, dict) for job in jobs):
            raise ValueError("unsupported Hermes job store")
        matches = [
            j
            for j in jobs
            if j.get("name") == template["name"] or j.get("script") == SCRIPT
        ]
        if len(matches) > 1:
            raise ValueError("name or wrapper conflict with another job")
        job = matches[0] if matches else None
        if job and (job.get("name") != template["name"] or job.get("script") != SCRIPT):
            raise ValueError("another job uses the name or wrapper")
        frozen = {key: val for key, val in template.items() if key != "enabled"}
        if (
            job
            and action in ("install", "enable")
            and (
                any(job.get(k) != v for k, v in frozen.items())
                or job.get("failure_deliver") not in (None, "local")
            )
        ):
            raise ValueError("installed job differs from reviewed declaration")
        if job is None and action == "enable":
            raise ValueError("install disabled before enabling")
        if action in ("install", "enable"):
            if wrapper.exists() or wrapper.is_symlink():
                if regular(wrapper) != source or wrapper.stat().st_uid != os.geteuid():
                    raise ValueError(
                        "existing wrapper differs from the reviewed release"
                    )
                if stat.S_IMODE(wrapper.stat().st_mode) != 0o700:
                    wrapper.chmod(0o700)
            elif action == "install":
                replace(wrapper, source, 0o700)
            else:
                raise ValueError("reviewed wrapper not installed")
        changed = False
        if action == "install" and job is None:
            jobs.append(
                dict(
                    template, id=secrets.token_hex(6), state="paused", next_run_at=None
                )
            )
            changed = True
        elif action == "enable" and job.get("enabled") is not True:
            job.update(
                enabled=True,
                state="scheduled",
                next_run_at=next_fire(),
                paused_at=None,
                paused_reason=None,
            )
            changed = True
        elif action == "disable" and job and job.get("enabled") is not False:
            job.update(enabled=False, state="paused", next_run_at=None)
            changed = True
        elif action == "remove" and job:
            if job.get("enabled") is not False:
                raise ValueError("disable before removing")
            jobs.remove(job)
            changed = True
        if changed:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                delete=False,
                dir=cron,
                prefix="jobs.json.pre-comfort-",
                suffix=".bak",
            ) as backup:
                backup.write(before)
                backup.flush()
                os.fsync(backup.fileno())
            if regular(jobs_file, private=True) != before:
                raise ValueError(
                    "jobs changed concurrently; retry after checking host state"
                )
            if "updated_at" in document or "schema_version" not in document:
                document["updated_at"] = datetime.now().astimezone().isoformat()
            replace(
                jobs_file,
                (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode(),
                0o600,
            )
        if action == "remove" and wrapper.exists() and regular(wrapper) == source:
            wrapper.unlink()
    return changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "enable", "disable", "remove"))
    action = parser.parse_args().action
    if (
        os.getenv("QINTOPIA_COMFORT_CRON_APPLY")
        != "approved-production-erhua-comfort-shadow"
    ):
        parser.error("explicit manual production apply approval required")
    if (
        not RELEASE.is_symlink()
        or RELEASE.resolve() not in Path(__file__).resolve().parents
    ):
        parser.error("run from the active immutable release")
    apply(PROFILE, RELEASE, action)
    subprocess.run(
        [str(RELEASE / "deploy/sidecar/scripts/sync-hermes-cron-snapshot.sh")],
        check=True,
    )
    print(f"erhua_comfort_cron={action} deliver=local")


if __name__ == "__main__":
    main()
