#!/usr/bin/env python3
"""Offline migration of Erhua's activity occurrence mapping; no Feishu calls."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from uuid import uuid4

# Import the runtime's mapping model without creating __pycache__ in the release.
_previous_dont_write_bytecode = sys.dont_write_bytecode
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from solitaire.feishu_writer import FeishuActivityMapping
finally:
    sys.path.pop(0)
    sys.dont_write_bytecode = _previous_dont_write_bytecode


MAPPING_PATH = Path("/home/ubuntu/.hermes/profiles/erhua/activity-feishu-mapping.json")
FREEZE_FLAG = "--maintenance-window-confirmed"
MAX_BYTES = 1024 * 1024
ADDITIONS = {
    "raw_solitaire_text": "群接龙原文",
    "activity_location": "活动地点",
    "activity_reminder_at": "活动前提醒时间",
    "activity_reminder_status": "活动前提醒状态",
}
REQUIRED_TYPES = {
    "activity_location": "single_select",
    "activity_type": "single_select",
    "activity_reminder_at": "datetime",
}
LEGACY_FIELDS = {
    "activity_id", "source_group_id", "source_message_id", "source_sender_id",
    "activity_subject", "activity_type", "raw_summary", "start_time",
    "solitaire_created_at", "participant_count", "participant_names", "last_seen_at", "status",
}
INHERITED_KEYS = ("enabled", "provider", "mode")


class Refused(ValueError):
    """A fixed status code, never an input value or OS exception message."""


class StatusParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise Refused("invalid_arguments")


def _sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _object(pairs: list) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise Refused("invalid_mapping")
    return result


def _invalid_number(_: str) -> None:
    raise Refused("invalid_mapping")


@dataclass(frozen=True)
class _FloatToken:
    # Constructed only by the JSON parser after number syntax validation.
    text: str


def _encode(value: object, level: int = 0) -> str:
    if isinstance(value, _FloatToken):
        return value.text
    if isinstance(value, (dict, list)) and value:
        indent = "  " * (level + 1)
        if isinstance(value, dict):
            entries = (json.dumps(k, ensure_ascii=False) + ": " + _encode(v, level + 1) for k, v in value.items())
            start, end = "{", "}"
        else:
            entries = (_encode(v, level + 1) for v in value)
            start, end = "[", "]"
        return start + "\n" + indent + (",\n" + indent).join(entries) + "\n" + "  " * level + end
    return json.dumps(value, ensure_ascii=False)


def _validate(root: dict, active: dict) -> None:
    # Mirror only the three keys inherited from root by FeishuActivityMapping.load.
    effective = {key: root[key] for key in INHERITED_KEYS if key in root}
    effective.update(active)
    if effective.get("enabled") is not True:
        raise Refused("mapping_not_enabled")
    for key in ("provider", "mode", "appTokenEnv", "tableIdEnv", "upsertKey", "recordIdStateKey"):
        if key in effective and (not isinstance(effective[key], str) or not effective[key].strip()):
            raise Refused("invalid_mapping")
    for key in ("fields", "fieldTypes"):
        values = effective.get(key, {})
        if not isinstance(values, dict) or any(
            not k.strip() or not isinstance(v, str) or not v.strip() for k, v in values.items()
        ):
            raise Refused("invalid_mapping")
    if not isinstance(effective.get("defaultFields", {}), dict):
        raise Refused("invalid_mapping")
    mapping = FeishuActivityMapping.from_dict(effective)
    defaults = FeishuActivityMapping()
    if (mapping.provider, mapping.app_token_env, mapping.table_id_env) != (
        defaults.provider, defaults.app_token_env, defaults.table_id_env
    ):
        raise Refused("unexpected_target")
    if not LEGACY_FIELDS.issubset(mapping.fields):
        raise Refused("invalid_mapping")
    upsert_key = mapping.upsert_key
    if upsert_key in ADDITIONS and upsert_key not in mapping.fields:
        raise Refused("upsert_key_conflict")
    if upsert_key in REQUIRED_TYPES and mapping.field_types.get(upsert_key) != REQUIRED_TYPES[upsert_key]:
        raise Refused("upsert_key_conflict")
    if mapping.validate():
        raise Refused("invalid_mapping")
    if mapping.mode != "live":
        raise Refused("mapping_not_live")
    affected_targets = set(ADDITIONS.values()) | {mapping.fields["activity_type"]}
    if affected_targets.intersection(mapping.default_fields) or len(set(mapping.fields.values())) != len(mapping.fields):
        raise Refused("field_conflict")


def _candidate(original: bytes) -> bytes:
    try:
        root = json.loads(
            original.decode("utf-8"), object_pairs_hook=_object,
            parse_float=_FloatToken, parse_constant=_invalid_number,
        )
        if not isinstance(root, dict):
            raise Refused("invalid_mapping")
        sinks = root.get("sinks", [])
        if not isinstance(sinks, list) or not all(isinstance(sink, dict) for sink in sinks):
            raise Refused("invalid_mapping")
        active = sinks[0] if sinks else root
        _validate(root, active)
        changed = False
        for key, additions in (("fields", ADDITIONS), ("fieldTypes", REQUIRED_TYPES)):
            values = active.setdefault(key, {})
            for name, expected in additions.items():
                if name not in values:
                    values[name] = expected
                    changed = True
                elif values[name] != expected:
                    raise Refused("field_conflict")
        if not changed:
            return original
        _validate(root, active)
        candidate = (_encode(root) + "\n").encode("utf-8")
        if len(candidate) > MAX_BYTES:
            raise Refused("invalid_mapping")
        return candidate
    except Refused:
        raise
    except (ValueError, RecursionError) as exc:
        raise Refused("invalid_mapping") from exc


@contextmanager
def _profile_directory():
    """Anchor I/O to the fixed directory; refuse symlinks in every path component."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(MAPPING_PATH.anchor, flags)
    try:
        for component in MAPPING_PATH.parent.parts[1:]:
            child = os.open(component, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        yield directory
    finally:
        os.close(directory)


def _version(info: os.stat_result) -> tuple:
    return (
        info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_uid, info.st_gid,
        info.st_size, info.st_mtime_ns, info.st_ctime_ns,
    )


def _no_xattrs(fd: int) -> None:
    # On Linux this includes POSIX ACLs as well as other metadata we cannot copy.
    listxattr = getattr(os, "listxattr", None)
    if listxattr is None:
        if sys.platform.startswith("linux"):
            raise Refused("unexpected_file_permissions")
    elif listxattr(fd):
        raise Refused("unexpected_file_permissions")


def _require_regular(info: os.stat_result) -> None:
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not (0 < info.st_size <= MAX_BYTES):
        raise Refused("unexpected_file")
    if info.st_mode & (stat.S_ISUID | stat.S_ISGID | stat.S_ISVTX):
        raise Refused("unexpected_file_permissions")


def _read(directory: int, name: str, *, backup_sha: str | None = None) -> tuple[bytes, os.stat_result]:
    # Inspect before opening to avoid opening devices at all. O_NONBLOCK also
    # prevents hanging if the file is swapped to a FIFO between stat and open.
    initial = os.stat(name, dir_fd=directory, follow_symlinks=False)
    _require_regular(initial)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
        info = os.fstat(stream.fileno())
        if _version(info) != _version(initial):
            raise Refused("file_changed")
        _no_xattrs(stream.fileno())
        content = stream.read(MAX_BYTES + 1)
        if backup_sha is not None:
            if (stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.geteuid()
                    or _sha(content) != backup_sha):
                raise Refused("invalid_backup")
            # Sync the exact validated inode, including when reusing a backup.
            os.fsync(stream.fileno())
        if len(content) != info.st_size or _version(os.fstat(stream.fileno())) != _version(info):
            raise Refused("file_changed")
    if _version(os.stat(name, dir_fd=directory, follow_symlinks=False)) != _version(info):
        raise Refused("file_changed")
    return content, info


@contextmanager
def _staged(directory: int, content: bytes, mode: int, owner: os.stat_result | None = None):
    name = f".{MAPPING_PATH.name}.{uuid4().hex}.tmp"
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            if owner is not None:
                info = os.fstat(fd)
                if (info.st_uid, info.st_gid) != (owner.st_uid, owner.st_gid):
                    os.fchown(fd, owner.st_uid, owner.st_gid)
            os.fchmod(fd, mode)
            _no_xattrs(fd)
            os.fsync(fd)
        yield name
    finally:
        try:
            os.unlink(name, dir_fd=directory)
        except FileNotFoundError:
            pass  # The staged inode was renamed to the target.


def _backup(directory: int, name: str, expected_sha: str) -> bytes:
    try:
        content, _ = _read(directory, name, backup_sha=expected_sha)
    except FileNotFoundError:
        raise
    except (OSError, Refused) as exc:
        raise Refused("invalid_backup") from exc
    return content


def _ensure_backup(directory: int, name: str, content: bytes, expected_sha: str) -> None:
    try:
        _backup(directory, name, expected_sha)
    except FileNotFoundError:
        with _staged(directory, content, 0o600) as pending:
            # Publish the fsynced backup without replacing any existing entry.
            os.link(pending, name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        _backup(directory, name, expected_sha)
    os.fsync(directory)


def _replace(directory: int, content: bytes, old: bytes, info: os.stat_result) -> None:
    with _staged(directory, content, stat.S_IMODE(info.st_mode), info) as pending:
        with _profile_directory() as current_directory:
            if not os.path.samestat(os.fstat(current_directory), os.fstat(directory)):
                raise Refused("file_changed")
        current_content, current_info = _read(directory, MAPPING_PATH.name)
        if current_content != old or _version(current_info) != _version(info):
            raise Refused("file_changed")
        os.replace(pending, MAPPING_PATH.name, src_dir_fd=directory, dst_dir_fd=directory)
        try:
            os.fsync(directory)
        except OSError as exc:
            raise Refused("durability_unknown") from exc


def _run(args: argparse.Namespace) -> dict[str, str]:
    with _profile_directory() as directory:
        mutating = args.action != "preview"
        if mutating:
            info = os.fstat(directory)
            if info.st_uid != os.geteuid() or info.st_mode & 0o022:
                raise Refused("unexpected_directory_permissions")
        try:
            fcntl.flock(directory, (fcntl.LOCK_EX if mutating else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Refused("migration_busy") from exc
        current, info = _read(directory, MAPPING_PATH.name)
        current_sha = _sha(current)
        if not mutating:
            candidate = _candidate(current)
            return {
                "status": "already_satisfied" if candidate == current else "ready",
                "original_sha256": current_sha,
                "candidate_sha256": _sha(candidate),
            }

        original_sha, candidate_sha = args.original_sha256, args.candidate_sha256
        backup = f"{MAPPING_PATH.name}.before-{original_sha}.bak"
        if args.action == "apply":
            if current_sha != original_sha:
                raise Refused("original_digest_mismatch")
            candidate = _candidate(current)
            if _sha(candidate) != candidate_sha:
                raise Refused("candidate_digest_mismatch")
            if candidate == current:
                return {"status": "already_satisfied", "original_sha256": original_sha, "candidate_sha256": candidate_sha}
            _ensure_backup(directory, backup, current, original_sha)
            _replace(directory, candidate, current, info)
            status = "applied"
        else:
            if current_sha != candidate_sha:
                raise Refused("candidate_digest_mismatch")
            try:
                original = _backup(directory, backup, original_sha)
            except FileNotFoundError as exc:
                raise Refused("missing_backup") from exc
            if original == current or _candidate(original) != current:
                raise Refused("invalid_backup")
            os.fsync(directory)
            _replace(directory, original, current, info)
            status = "rolled_back"
        return {"status": status, "original_sha256": original_sha, "candidate_sha256": candidate_sha}


def main(argv: list[str] | None = None) -> int:
    parser = StatusParser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("preview", allow_abbrev=False)
    for action in ("apply", "rollback"):
        command = actions.add_parser(action, allow_abbrev=False)
        command.add_argument("--original-sha256", required=True)
        command.add_argument("--candidate-sha256", required=True)
        command.add_argument(FREEZE_FLAG, action="store_true", required=True)
    code = 0
    try:
        args = parser.parse_args(argv)
        if args.action != "preview" and not all(
            re.fullmatch(r"[0-9a-f]{64}", value) for value in (args.original_sha256, args.candidate_sha256)
        ):
            raise Refused("invalid_digest")
        report = _run(args)
    except Refused as exc:
        code, report = 1, {"status": str(exc)}
    except OSError:
        code, report = 1, {"status": "filesystem_error"}
    print(json.dumps(report))
    return code


if __name__ == "__main__":
    sys.exit(main())
