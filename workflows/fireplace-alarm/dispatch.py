"""Deliver pending notifications through the designated Hermes profile."""

import argparse
import errno
import json
import logging
import os
import queue
import sqlite3
import threading
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

# systemd uses isolated Python. This directory is part of the root-owned release.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import binding
import state


HERMES = "/usr/local/bin/hermes"
TEMPLATES = Path(__file__).resolve().parents[2] / "skills/qintopia-tuya-sensors/references/alarm-messages.json"
HAZARDS = {1: "烟雾", 2: "一氧化碳", 3: "烟雾和一氧化碳"}


def report_time(ms, *, precise=False):
    stamp = datetime.fromtimestamp(ms // 1000, ZoneInfo("Asia/Shanghai"))
    suffix = f".{ms % 1000:03d}" if precise else ""
    return stamp.strftime("%Y-%m-%d %H:%M:%S") + suffix + "（北京时间）"


def render(job, templates):
    if job["kind"] == "drill":
        return "测试｜非警报\n一楼壁炉区报警器自检成功。本条仅验证通知通道，不是现场安全确认。"
    hazard = HAZARDS[job["hazards"]]
    reported = report_time(job["reported_at"])
    if job["kind"] == "recovery":
        return "设备状态更新｜一楼壁炉区\n\n" + templates["恢复"].format(time=reported, hazard=hazard)
    reports = job["reports"]
    separate = len(set(reports.values())) > 1
    if separate:
        reported = "；".join(f"{HAZARDS[mask]} {report_time(reports[code], precise=True)}"
                             for code, mask in state.SIGNALS.items() if code in reports)
    header = hazard + ("同时报警" if job["hazards"] == 3 and not separate else "报警")
    parts = [f"🚨 紧急撤离｜一楼壁炉区{header}", templates[hazard]]
    if job["profile"] == "anan":
        parts.append(templates["当班同事"])
    parts.append(f"设备上报时间 {reported}｜第 {job['ordinal']}/3 次提醒")
    return "\n\n".join(parts)


class LaunchFailure(Exception):
    """The local operating system could not start Hermes."""


def _launch(profile, target, text):
    # No generic send helper. The live adapter supports only the verified Erhua route.
    if profile != "erhua" or not binding.fixed_community(target):
        raise binding.Unavailable("no verified proactive route")
    command = [HERMES, "-p", profile, "send", "--json", "--to", target, text]
    try:
        return subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                env={"HOME": str(binding.HOME), "PATH": "/usr/local/bin:/usr/bin:/bin"},
                                cwd=binding.HOME)
    except OSError as err:
        if err.errno not in (errno.ENOENT, errno.EACCES, errno.EAGAIN, errno.ENOMEM, errno.ENOEXEC,
                             errno.ENOTDIR, errno.EPERM, errno.EMFILE, errno.ENFILE, errno.E2BIG, errno.ETXTBSY):
            raise
        raise LaunchFailure(type(err).__name__) from err


RECEIPT_SECONDS = state.RECEIPT_MS / 1000
MAX_CHILDREN = 32
MAX_OUTPUT = 65536
SHADOW_BACKOFF = 5


def _collect(child, profile, target, *, deadline):
    with child:
        try:
            stdout, _ = child.communicate(timeout=max(0, deadline - time.monotonic()))
        except (OSError, subprocess.TimeoutExpired) as err:
            child.kill()
            child.wait()
            return "unknown", type(err).__name__
    return _receipt(profile, target, stdout, child.returncode)


def _receipt(profile, target, stdout, returncode):
    try:
        reply = json.loads(stdout)
    except ValueError:
        return "unknown", f"invalid-receipt/exit-{returncode}"
    if not isinstance(reply, dict) or reply.get("success") is not True:
        return "unknown", f"unconfirmed/exit-{returncode}"
    if profile == "anan":
        if (reply.get("platform") == "wecom" and reply.get("chat_id") == target.split(":", 1)[1]
                and reply.get("profile", profile) == profile and reply.get("target", target) == target
                and binding.message_id(profile, reply.get("message_id"))):
            return "accepted", str(reply["message_id"])
    elif profile == "erhua" and target.startswith("qiwe:"):
        response = reply.get("raw_response")
        if isinstance(response, dict) and type(response.get("code")) is int and response["code"] == 0:
            data = response.get("data")
            for envelope in (reply, response, data):
                if not isinstance(envelope, dict):
                    continue
                for field, expected in (("platform", "qiwe"), ("profile", profile), ("target", target),
                                        ("chat_id", target[5:]), ("chatId", target[5:]), ("toId", target[5:])):
                    if field in envelope and str(envelope[field]) != expected:
                        return "unknown", "receipt-mismatch"
            if (isinstance(data, dict) and type(data.get("isSendSuccess")) is int and data["isSendSuccess"] == 1
                    and binding.message_id(profile, data.get("msgServerId"))):
                return "accepted", str(data["msgServerId"])
    return "unknown", "receipt-mismatch"


def read_shadow(run=subprocess.run):
    try:
        result = run(["/usr/local/bin/qintopia-sensors", "read", "烟雾报警器"],
                     capture_output=True, text=True, timeout=12, check=False)
        # The local CLI returns 1 for a partially successful query. Valid readings
        # still carry evidence, including a second hazard that must block recovery.
        if result.returncode not in (0, 1):
            return []
        rows = json.loads(result.stdout)["devices"]
        device, = [d for d in rows if d["name"] == "烟雾报警器" and d["area"] == "一楼壁炉区"]
        points = []
        for reading in device["readings"]:
            code, value = reading["code"], reading.get("value")
            if code not in state.SIGNALS or reading.get("status") != "ok" or value not in ("normal", "alarm"):
                continue
            at = reading.get("reported_at_ms")
            if type(at) is not int:
                # Older query services expose an ISO timestamp only. Never round it up.
                try:
                    stamp = datetime.fromisoformat(reading["reported_at"])
                except (ValueError, KeyError, TypeError):
                    continue
                if not stamp.tzinfo:
                    continue
                at = int(stamp.timestamp()) * 1000 + stamp.microsecond // 1000
            points.append({"code": code, "value": value, "time": at})
        return points
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as err:
        logging.warning("could not check a delayed alarm against cloud status: %s", type(err).__name__)
        return []


def audit(job, status, now):
    logging.info("delivery profile=%s generation=%d kind=%s incident=%d ordinal=%d attempt=%d status=%s at_ms=%d",
                 job["profile"], job["generation"], job["kind"], job["incident"], job["ordinal"], job["attempt"], status, now)


def start(db, job, templates, resolve, launch, clock, check_observer=lambda: None):
    profile = job["profile"]
    with state.profile_fence(db, profile):
        try:
            proof, expires, target = resolve(profile, clock())
        except binding.Unavailable:
            proof, expires, target = None, 0, None
        with state.transaction(db):
            now = clock()
            mount = db.execute(f"SELECT binding,expires FROM mounts WHERE profile=? AND generation=? AND {state.ELIGIBLE}",
                               (profile, job["generation"], now, now)).fetchone()
            check_observer()  # After potentially slow proof resolution, before intent.
            if job['kind'] == 'drill' and now >= job['expires'] and mount:
                if state.finish(db, job, 'expired', 'drill expired', now):
                    audit(job, 'expired', now)
                    return 'expired'
            if not mount or not state.launchable(db, job, now):
                if state.finish(db, job, "suppressed", "no longer eligible", now):
                    audit(job, "suppressed", now)
                return "suppressed"
            if mount["binding"] != proof or expires <= now:
                db.execute("UPDATE mounts SET binding=NULL,expires=0,generation=generation+1 WHERE profile=?", (profile,))
                state.finish(db, job, "unavailable", "binding unavailable", now)
                state.suppress_unstarted(db, profile, job["generation"], now)
                audit(job, "unavailable", now)
                return "unavailable"
            text = render(job, templates)
            state.initiation(db, job, now, intent=True)
        initiated = dict(job, intent=True)
        audit(job, "intent", now)
        deadline = time.monotonic() + RECEIPT_SECONDS
        called = clock()
        try:
            child = launch(profile, target, text)
        except (LaunchFailure, OSError, binding.Unavailable) as err:
            status = ("failed" if isinstance(err, LaunchFailure) else
                      "unavailable" if isinstance(err, binding.Unavailable) else "unknown")
            with state.transaction(db):
                finished = clock()
                state.finish(db, initiated, status, type(err).__name__, finished)
            audit(job, status, finished)
            return status
        try:
            state.initiation(db, job, called, intent=False)
        except sqlite3.Error as err:
            # The process exists. Its observer must take ownership even when the
            # optional launch timestamp could not be persisted.
            audit(job, "launch-record-error/" + type(err).__name__, called)
        else:
            audit(job, "launched", called)
        return initiated, child, target, deadline


def complete(db, started, collect, clock):
    job, child, target, deadline = started
    try:
        kwargs = {"deadline": deadline} if collect is _collect else {}
        status, receipt = collect(child, job["profile"], target, **kwargs)
    except (OSError, subprocess.SubprocessError) as err:
        status, receipt = "unknown", type(err).__name__
    finished = clock()
    if state.finish(db, job, status, receipt, finished):
        audit(job, status, finished)
    return status


def deliver(db, job, templates, *, resolve=binding.resolve, launch=_launch, collect=_collect, clock=state.now_ms):
    started = start(db, job, templates, resolve, launch, clock)
    return started if isinstance(started, str) else complete(db, started, collect, clock)


def poll_channel(child, profile, target, deadline, buffer):
    """Nonblocking, bounded stdout per child; stdout contains the platform receipt."""
    exited = child.poll() is not None
    if not exited and time.monotonic() >= deadline:
        return "unknown", "receipt-timeout"
    fd = child.stdout.fileno()
    os.set_blocking(fd, False)
    while True:
        try:
            chunk = os.read(fd, MAX_OUTPUT + 1 - len(buffer))
        except BlockingIOError:
            # Even an inherited pipe held by a descendant has an absolute deadline.
            if time.monotonic() >= deadline:
                return "unknown", "receipt-timeout"
            return None
        if not chunk:
            if child.poll() is not None:
                return _receipt(profile, target, buffer, child.returncode)
            return None
        buffer.extend(chunk)
        if len(buffer) > MAX_OUTPUT:
            return "unknown", "receipt-too-large"
        if not exited:
            return None


def reap_channel(child):
    """Nonblocking cleanup. The caller keeps the slot until the child is reaped."""
    if isinstance(child, subprocess.Popen):
        if child.poll() is None:
            child.kill()
            if child.poll() is None:
                return False
        if child.stdout is not None:
            child.stdout.close()
    return True


WRITE_DELAYS = (0.05, 0.15, 0.4)


@dataclass
class Observation:
    job: dict
    child: object
    target: str
    deadline: float
    buffer: bytearray = field(default_factory=bytearray)
    result: tuple | None = None
    finished: int | None = None
    errors: int = 0
    retry_at: float = 0

    def advance(self, db, poll):
        if self.result is None:
            try:
                self.result = poll(self.child, self.job['profile'], self.target, self.deadline, self.buffer)
            except Exception as err:
                self.result = ('unknown', type(err).__name__)
            if self.result is None:
                return False
            self.finished = state.now_ms()
        try:
            if not reap_channel(self.child):
                return False
        except (ValueError, OSError) as err:
            audit(self.job, 'cleanup-error/' + type(err).__name__, self.finished)
            return False
        if time.monotonic() < self.retry_at:
            return False
        try:
            if state.finish(db, self.job, *self.result, self.finished):
                audit(self.job, self.result[0], self.finished)
        except Exception as err:
            audit(self.job, 'receipt-error/' + type(err).__name__, self.finished)
            if self.errors < len(WRITE_DELAYS):
                self.retry_at = time.monotonic() + WRITE_DELAYS[self.errors]
                self.errors += 1
                return False
        return True


class Receipts:
    """One observer multiplexes all deadlines, regardless of incident/collector age."""
    def __init__(self, path, poll):
        self.path, self.poll = path, poll
        self.inbox, self.done = queue.Queue(), queue.Queue()
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.error = None
        self.owned = {}  # Main thread retains ownership until observer confirms reaping.
        self.thread = threading.Thread(target=self._run)

    def _run(self):
        try:
            self.observe()
        except BaseException as err:
            self.error = type(err).__name__
        finally:
            self.ready.set()  # Also wakes startup on failure.

    def check(self):
        if self.error or not self.thread.is_alive():
            raise RuntimeError(f"receipt observer unavailable: {self.error or 'stopped'}")

    def submit(self, started):
        self.owned[id(started[0])] = started
        self.inbox.put(started)

    def drain(self):
        while True:
            try:
                del self.owned[self.done.get_nowait()]
            except queue.Empty:
                return

    def admit(self, kind):
        self.check()
        return len(self.owned) < MAX_CHILDREN and (kind == 'alarm' or
            all(entry[0]['kind'] == 'alarm' for entry in self.owned.values()))

    def __enter__(self):
        self.thread.start()
        self.ready.wait()
        self.check()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join()
        # Nobody else may touch these children now. A failure concurrent with
        # Popen/submit cannot strand a process in a dead observer's inbox.
        self.drain()
        for _, child, _, _ in self.owned.values():
            while not reap_channel(child):
                time.sleep(0.01)
        if self.error:
            raise RuntimeError(f"receipt observer unavailable: {self.error}")

    def observe(self):
        pending = []
        with closing(state.connect(self.path)) as db:
            # A locked database must not block the observation of other pipes.
            db.execute('PRAGMA busy_timeout=0')
            self.ready.set()
            while True:
                stopping = self.stop.is_set()
                while True:
                    try:
                        started = self.inbox.get_nowait()
                    except queue.Empty:
                        break
                    pending.append(Observation(*started))
                if not pending and stopping:
                    return
                for entry in pending[:]:
                    if entry.advance(db, self.poll):
                        pending.remove(entry)
                        self.done.put(id(entry.job))
                time.sleep(0.02)


def serve(profile, *, path=state.DATABASE, stop=lambda: False, resolve=binding.resolve,
          launch=_launch, poll=poll_channel, verify_late=read_shadow):
    templates = json.loads(TEMPLATES.read_text())
    with (closing(state.connect(path)) as db, state.profile_fence(db, profile, worker=True),
          ThreadPoolExecutor(max_workers=1) as shadows, Receipts(path, poll) as receipts):
        state.initialize(db, state.now_ms())
        state.reclaim(db, profile, state.now_ms())
        logging.info("ready profile=%s", profile)
        query = queried = backoff_plan = None
        retry_at = 0
        def query_shadow():
            return verify_late(), state.now_ms()

        while not stop():
            receipts.check()
            receipts.drain()
            candidate = state.plan(db, profile)
            snapshot = checked_at = None
            if query is not None and query.done():
                try:
                    result, checked_at = query.result()
                except Exception as err:
                    checked_at = state.now_ms()
                    logging.warning("shadow failure profile=%s error=%s", profile, type(err).__name__)
                    result = []
                query = None
                if state.same_plan(queried, candidate):
                    snapshot = result or []
                else:
                    logging.info("discarded stale shadow profile=%s", profile)
            if candidate and candidate["late"] and snapshot is None:
                pause = backoff_plan and state.same_plan(backoff_plan, candidate) and time.monotonic() < retry_at
                if query is None and not pause:
                    queried, query = candidate, shadows.submit(query_shadow)
                candidate = None
            if candidate:
                job = state.reserve(db, profile, candidate, snapshot=snapshot, admit=receipts.admit, checked_at=checked_at)
                if job:
                    started = start(db, job, templates, resolve, launch, state.now_ms, receipts.check)
                    if not isinstance(started, str):
                        receipts.submit(started)
                elif snapshot is not None:
                    backoff_plan, retry_at = candidate, time.monotonic() + SHADOW_BACKOFF
            time.sleep(0.05)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", choices=state.PROFILES)
    parser.add_argument("--deliver", action="store_true", help="deliver via the host's configured Hermes route")
    args = parser.parse_args()
    if not args.deliver:
        parser.error("No sender started. Run the offline tests, or explicitly enable reviewed delivery with --deliver.")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.profile == 'anan':
        import anan_once
        anan_once.serve()
    else:
        serve(args.profile)
