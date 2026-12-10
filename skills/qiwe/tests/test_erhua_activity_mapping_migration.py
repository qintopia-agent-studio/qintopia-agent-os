"""Local-only acceptance tests for the fixed-path Erhua migration CLI."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from decimal import Decimal
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import migrate_erhua_activity_mapping as migration
from solitaire.feishu_writer import FeishuActivityMapping


NEW_FIELDS = {
    "raw_solitaire_text": "群接龙原文",
    "activity_location": "活动地点",
    "activity_reminder_at": "活动前提醒时间",
    "activity_reminder_status": "活动前提醒状态",
}
NEW_TYPES = {"activity_location": "single_select", "activity_type": "single_select", "activity_reminder_at": "datetime"}


def old_mapping():
    return {
        "enabled": True,
        "provider": "feishu_bitable",
        "mode": "live",
        "appTokenEnv": "QINTOPIA_FEISHU_ACTIVITY_APP_TOKEN",
        "tableIdEnv": "QINTOPIA_FEISHU_ACTIVITY_TABLE_ID",
        "upsertKey": "activity_id",
        "recordIdStateKey": "simulated-record-key",
        "fields": {
            "activity_id": "活动ID",
            "source_group_id": "群ID",
            "source_message_id": "最后接龙消息ID",
            "source_sender_id": "发起人",
            "activity_subject": "活动内容",
            "activity_type": "活动类型",
            "raw_summary": "活动信息",
            "start_time": "活动计划时间",
            "solitaire_created_at": "接龙发起时间",
            "participant_count": "参与人数",
            "participant_names": "参与人名单",
            "last_seen_at": "最后更新时间",
            "status": "活动状态",
        },
        "fieldTypes": {"start_time": "datetime", "participant_count": "number", "preview_extension": "text"},
        "defaultFields": {"活动状态": "待执行", "补录状态": "未补录"},
        "extension": {"exact": ["非公开模拟内容", 42, True, None]},
    }


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ErhuaActivityMappingMigrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.profile = Path(temp.name).resolve() / "profile"
        self.profile.mkdir(mode=0o700)
        self.path = self.profile / "activity-feishu-mapping.json"
        mapping_path = patch.object(migration, "MAPPING_PATH", self.path)
        mapping_path.start()
        self.addCleanup(mapping_path.stop)

    def write_mapping(self, payload=None):
        # Deliberately use noncanonical whitespace and a high-precision value
        # to exercise both semantic preservation and byte-exact rollback.
        data = json.dumps(old_mapping() if payload is None else payload, ensure_ascii=False)
        data = (" " + data.replace("42, true, null", "42.1234567890123456789012345, true, null") + "\r\n").encode()
        self.path.write_bytes(data)
        self.path.chmod(0o640)
        return data

    def invoke(self, action, *, approved=None, extra=(), status=None):
        args = [action]
        if approved is not None:
            args.extend(("--original-sha256", approved["original_sha256"],
                         "--candidate-sha256", approved["candidate_sha256"], "--maintenance-window-confirmed"))
        args.extend(extra)
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = migration.main(args)
        self.assertEqual(stderr.getvalue(), "")
        self.assertNotIn("非公开模拟内容", stdout.getvalue())
        response = json.loads(stdout.getvalue())
        self.assertLessEqual(response.keys(), {"status", "original_sha256", "candidate_sha256"})
        if status is not None:
            self.assertEqual(response["status"], status)
        return code, response

    def preview(self):
        code, result = self.invoke("preview", status="ready")
        self.assertEqual(code, 0)
        return result

    def backup(self, approved):
        return self.profile / f"{self.path.name}.before-{approved['original_sha256']}.bak"

    def test_top_level_and_first_sink_roundtrip_with_actual_loader(self):
        for layout in ("top", "empty_sinks", "nested"):
            with self.subTest(layout=layout):
                payload = old_mapping()
                if layout == "nested":
                    payload = {key: payload.pop(key) for key in ("enabled", "provider", "mode")} | {
                        "fields": {"irrelevant": "root fields"},
                        "sinks": [payload, {"provider": "simulated-other-provider", "extra": [1, 2, 3]}],
                    }
                elif layout == "empty_sinks":
                    payload["sinks"] = []
                data = self.write_mapping(payload)
                first = FeishuActivityMapping.load(str(self.path))
                self.assertEqual(len(first.fields), 13)
                before = self.path.stat()
                approved = self.preview()
                self.assertEqual(approved["original_sha256"], sha(data))
                self.assertEqual(self.path.read_bytes(), data)
                self.assertEqual(self.path.stat().st_mtime_ns, before.st_mtime_ns)
                self.assertEqual(list(self.profile.iterdir()), [self.path])

                self.assertEqual(self.invoke("apply", approved=approved, status="applied")[0], 0)
                self.assertEqual(sha(self.path.read_bytes()), approved["candidate_sha256"])
                self.assertNotEqual(self.path.stat().st_ino, before.st_ino)
                self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)
                self.assertEqual((self.path.stat().st_uid, self.path.stat().st_gid), (before.st_uid, before.st_gid))
                mapping = FeishuActivityMapping.load(str(self.path))
                self.assertEqual(len(mapping.fields), 17)
                self.assertEqual(mapping.fields, first.fields | NEW_FIELDS)
                self.assertEqual(mapping.field_types, first.field_types | NEW_TYPES)
                self.assertEqual(mapping.validate(), [])
                expected = deepcopy(json.loads(data, parse_float=Decimal))
                active = expected["sinks"][0] if layout == "nested" else expected
                active["fields"].update(NEW_FIELDS)
                active["fieldTypes"].update(NEW_TYPES)
                self.assertEqual(json.loads(self.path.read_bytes(), parse_float=Decimal), expected)
                backup = self.backup(approved)
                self.assertEqual(backup.read_bytes(), data)
                self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
                self.assertEqual(set(self.profile.iterdir()), {self.path, backup})
                backup_stat = backup.stat()

                code, satisfied = self.invoke("preview", status="already_satisfied")
                self.assertEqual(code, 0)
                self.assertEqual(satisfied["original_sha256"], approved["candidate_sha256"])
                self.assertEqual(satisfied["original_sha256"], satisfied["candidate_sha256"])
                self.assertEqual(self.invoke("apply", approved=approved, status="original_digest_mismatch")[0], 1)
                self.assertEqual(self.invoke("apply", approved=satisfied, status="already_satisfied")[0], 0)
                self.assertEqual(self.invoke("rollback", approved=approved, status="rolled_back")[0], 0)
                self.assertEqual(self.path.read_bytes(), data)
                self.assertEqual(sha(self.path.read_bytes()), approved["original_sha256"])
                self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)
                self.assertEqual(self.invoke("rollback", approved=approved, status="candidate_digest_mismatch")[0], 1)
                self.assertEqual(self.invoke("apply", approved=approved, status="applied")[0], 0)
                self.assertEqual(backup.read_bytes(), data)
                self.assertEqual(backup.stat().st_ino, backup_stat.st_ino)
                self.assertEqual(backup.stat().st_mtime_ns, backup_stat.st_mtime_ns)
                backup.unlink()

    def test_partial_correct_migration_is_completed_without_overwriting(self):
        payload = old_mapping()
        payload["fields"]["activity_location"] = "活动地点"
        payload["fields"]["activity_detail"] = "模拟额外列"
        payload["fieldTypes"]["activity_type"] = "single_select"
        self.write_mapping(payload)
        self.assertEqual(self.invoke("apply", approved=self.preview(), status="applied")[0], 0)
        loaded = FeishuActivityMapping.load(str(self.path))
        self.assertEqual(loaded.fields, payload["fields"] | NEW_FIELDS)
        self.assertEqual(loaded.field_types, payload["fieldTypes"] | NEW_TYPES)

    def test_disabled_wrong_target_conflicts_and_invalid_structure_are_refused(self):
        for change, status in (
            ({"enabled": False}, "mapping_not_enabled"),
            ({"enabled": "true"}, "mapping_not_enabled"),
            ({"tableIdEnv": "SIMULATED_OTHER_TABLE"}, "unexpected_target"),
            ({"appTokenEnv": "SIMULATED_OTHER_APP"}, "unexpected_target"),
            ({"mode": "invalid"}, "invalid_mapping"),
            ({"fieldTypes": {"activity_type": "text"}}, "field_conflict"),
            ({"fieldTypes": {"activity_reminder_at": "number"}}, "field_conflict"),
            ({"sinks": {}}, "invalid_mapping"),
            ({"sinks": ["wrong"]}, "invalid_mapping"),
            ({"defaultFields": []}, "invalid_mapping"),
            ({"fields": old_mapping()["fields"] | {"activity_location": "其他列"}}, "field_conflict"),
            ({"fields": old_mapping()["fields"] | {"custom_key": "活动地点"}}, "field_conflict"),
        ):
            with self.subTest(change=change):
                data = self.write_mapping(old_mapping() | change)
                self.assertEqual(self.invoke("preview", status=status)[0], 1)
                self.assertEqual(self.invoke("apply", approved={
                    "original_sha256": sha(data), "candidate_sha256": "c" * 64,
                }, status=status)[0], 1)
                self.assertEqual(self.path.read_bytes(), data)
                self.assertEqual(list(self.profile.iterdir()), [self.path])

    def test_missing_or_nonlive_mode_truncated_baseline_and_lookup_changes_refused(self):
        for layout in ("top", "inherited"):
            for scenario, status in (
                ("missing mode", "mapping_not_live"), ("dry run", "mapping_not_live"),
                ("missing legacy", "invalid_mapping"), ("retype lookup", "upsert_key_conflict"),
                ("add lookup", "upsert_key_conflict"), ("new target default", "field_conflict"),
                ("activity type default", "field_conflict"),
            ):
                with self.subTest(layout=layout, scenario=scenario):
                    active = old_mapping()
                    if scenario == "missing mode":
                        del active["mode"]
                    elif scenario == "dry run":
                        active["mode"] = "dry_run"
                    elif scenario == "missing legacy":
                        del active["fields"]["source_sender_id"]
                    elif scenario == "retype lookup":
                        active["upsertKey"] = "activity_type"
                    elif scenario == "add lookup":
                        active["upsertKey"] = "raw_solitaire_text"
                    elif scenario == "new target default":
                        active["defaultFields"]["活动地点"] = "模拟冲突"
                    else:
                        active["defaultFields"][active["fields"]["activity_type"]] = "模拟冲突"
                    payload = active
                    if layout == "inherited":
                        payload = {key: active.pop(key) for key in ("enabled", "provider", "mode") if key in active}
                        payload["sinks"] = [active]
                    data = self.write_mapping(payload)
                    self.assertEqual(self.invoke("preview", status=status)[0], 1)
                    approved = {"original_sha256": sha(data), "candidate_sha256": "c" * 64}
                    self.assertEqual(self.invoke("apply", approved=approved, status=status)[0], 1)
                    self.assertEqual(self.path.read_bytes(), data)
                    self.assertEqual(list(self.profile.iterdir()), [self.path])

    def test_float_tokens_keep_exact_spelling_and_runtime_behavior(self):
        tokens = (b"-0e0", b"123456789012345678901234567890.1234567890123456789e-0029")
        payload = old_mapping()
        payload["defaultFields"]["模拟数值"] = ["negative-zero", "precise-float"]
        payload["extension"]["floats"] = payload["defaultFields"]["模拟数值"]
        data = self.write_mapping(payload).replace(b'"negative-zero"', tokens[0]).replace(b'"precise-float"', tokens[1])
        self.path.write_bytes(data)
        loaded_before = FeishuActivityMapping.load(str(self.path)).default_fields["模拟数值"]
        approved = self.preview()
        self.assertEqual(self.invoke("apply", approved=approved, status="applied")[0], 0)
        candidate = self.path.read_bytes()
        for token in tokens:
            self.assertEqual(candidate.count(token), 2)
        loaded_after = FeishuActivityMapping.load(str(self.path)).default_fields["模拟数值"]
        for values in (loaded_before, loaded_after, json.loads(candidate)["extension"]["floats"]):
            self.assertTrue(all(type(value) is float for value in values))
            self.assertEqual([value.hex() for value in values], [json.loads(token).hex() for token in tokens])
        self.assertEqual(self.invoke("rollback", approved=approved, status="rolled_back")[0], 0)
        self.assertEqual(self.path.read_bytes(), data)

    def test_malformed_json_is_refused(self):
        for data in (b'[]', b'{"enabled":false,"enabled":true}', b'{"extension":NaN}', b'{\xff}', b'{"number":' + b'1' * 5000 + b'}'):
            with self.subTest(size=len(data)):
                self.path.write_bytes(data)
                self.assertEqual(self.invoke("preview", status="invalid_mapping")[0], 1)
                self.assertEqual(self.path.read_bytes(), data)

    def test_no_path_override_and_missing_maintenance_confirmation(self):
        data = self.write_mapping()
        approved = self.preview()
        self.assertEqual(self.invoke("preview", extra=("--path", "forbidden"), status="invalid_arguments")[0], 1)
        for action in ("apply", "rollback"):
            self.assertEqual(self.invoke(action, extra=(
                "--original-sha256", approved["original_sha256"], "--candidate-sha256", approved["candidate_sha256"],
            ), status="invalid_arguments")[0], 1)
            self.assertEqual(self.invoke(action, approved=approved | {"original_sha256": "../forbidden"}, status="invalid_digest")[0], 1)
        self.assertEqual(self.path.read_bytes(), data)
        self.assertEqual(list(self.profile.iterdir()), [self.path])

    def test_original_and_candidate_digest_drift_do_not_write(self):
        data = self.write_mapping()
        approved = self.preview()
        self.assertEqual(self.invoke("apply", approved=approved | {"candidate_sha256": "c" * 64}, status="candidate_digest_mismatch")[0], 1)
        self.path.write_bytes(data + b" ")
        self.assertEqual(self.invoke("apply", approved=approved, status="original_digest_mismatch")[0], 1)
        self.assertEqual(self.path.read_bytes(), data + b" ")
        self.assertFalse(self.backup(approved).exists())
        self.path.write_bytes(data)
        self.assertEqual(self.invoke("apply", approved=approved, status="applied")[0], 0)
        drifted_candidate = self.path.read_bytes() + b" "
        self.path.write_bytes(drifted_candidate)
        self.assertEqual(self.invoke("rollback", approved=approved, status="candidate_digest_mismatch")[0], 1)
        self.assertEqual(self.path.read_bytes(), drifted_candidate)
        self.assertEqual(self.backup(approved).read_bytes(), data)

    def test_backup_anomalies_never_replace_current_or_evidence(self):
        data = self.write_mapping()
        approved = self.preview()
        backup = self.backup(approved)
        backup.write_bytes(b"unexpected")
        backup.chmod(0o600)
        self.assertEqual(self.invoke("apply", approved=approved, status="invalid_backup")[0], 1)
        self.assertEqual(backup.read_bytes(), b"unexpected")
        self.assertEqual(self.path.read_bytes(), data)
        backup.unlink()
        self.assertEqual(self.invoke("apply", approved=approved, status="applied")[0], 0)
        candidate = self.path.read_bytes()
        backup.chmod(0o640)
        self.assertEqual(self.invoke("rollback", approved=approved, status="invalid_backup")[0], 1)
        self.assertEqual(self.path.read_bytes(), candidate)
        backup.unlink()
        self.assertEqual(self.invoke("rollback", approved=approved, status="missing_backup")[0], 1)
        backup.symlink_to(self.path)
        self.assertEqual(self.invoke("rollback", approved=approved, status="invalid_backup")[0], 1)
        self.assertTrue(backup.is_symlink())
        self.assertEqual(self.path.read_bytes(), candidate)

    def test_rollback_refuses_unrelated_bytes_even_when_hashes_match(self):
        self.write_mapping()
        first = self.preview()
        self.assertEqual(self.invoke("apply", approved=first, status="applied")[0], 0)
        alternate = old_mapping()
        alternate["extension"]["unrelated"] = True
        original = self.write_mapping(alternate)
        second = self.preview()
        self.assertEqual(self.invoke("apply", approved=second, status="applied")[0], 0)
        candidate = self.path.read_bytes()
        mismatched = first | {"candidate_sha256": second["candidate_sha256"]}
        first_backup = self.backup(first)
        first_bytes = first_backup.read_bytes()
        self.assertEqual(self.invoke("rollback", approved=mismatched, status="invalid_backup")[0], 1)
        self.assertEqual(self.path.read_bytes(), candidate)
        self.assertEqual(first_backup.read_bytes(), first_bytes)
        self.assertEqual(self.backup(second).read_bytes(), original)

    def test_unsafe_path_types_are_rejected_without_reading_alternate_file(self):
        data = self.write_mapping()
        other = self.profile.parent / "referent.json"
        self.path.rename(other)
        self.path.symlink_to(other)
        self.assertEqual(self.invoke("preview", status="unexpected_file")[0], 1)
        self.path.unlink()
        os.link(other, self.path)
        self.assertEqual(self.invoke("preview", status="unexpected_file")[0], 1)
        self.path.unlink()
        os.mkfifo(self.path)
        self.assertEqual(self.invoke("preview", status="unexpected_file")[0], 1)
        self.path.unlink()
        self.path.mkdir()
        self.assertEqual(self.invoke("preview", status="unexpected_file")[0], 1)
        self.path.rmdir()
        real_profile = self.profile.parent / "real"
        self.profile.rename(real_profile)
        self.profile.symlink_to(real_profile, target_is_directory=True)
        (real_profile / self.path.name).write_bytes(data)
        self.assertEqual(self.invoke("preview", status="filesystem_error")[0], 1)
        self.assertEqual(other.read_bytes(), data)

    def test_mutation_requires_safe_path_metadata_and_exclusive_directory_lock(self):
        self.write_mapping()
        approved = self.preview()
        self.profile.chmod(0o770)
        self.assertEqual(self.invoke("apply", approved=approved, status="unexpected_directory_permissions")[0], 1)
        self.profile.chmod(0o700)
        self.path.chmod(0o1640)
        self.assertEqual(self.invoke("apply", approved=approved, status="unexpected_file_permissions")[0], 1)
        self.path.chmod(0o640)
        directory = os.open(self.profile, os.O_DIRECTORY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.invoke("apply", approved=approved, status="migration_busy")[0], 1)
        finally:
            os.close(directory)
        self.assertFalse(self.backup(approved).exists())

    def test_unsupported_xattrs_are_refused_before_replacement(self):
        data = self.write_mapping()
        approved = self.preview()
        for attr in ("user.simulated", "system.posix_acl_access", "security.capability"):
            with self.subTest(attr=attr), patch.object(migration.os, "listxattr", return_value=[attr], create=True):
                self.assertEqual(self.invoke("preview", status="unexpected_file_permissions")[0], 1)
                self.assertEqual(self.invoke("apply", approved=approved, status="unexpected_file_permissions")[0], 1)
                self.assertEqual(self.path.read_bytes(), data)
                self.assertEqual(list(self.profile.iterdir()), [self.path])
        with patch.object(migration.os, "listxattr", None, create=True), patch.object(migration.sys, "platform", "linux"):
            self.assertEqual(self.invoke("apply", approved=approved, status="unexpected_file_permissions")[0], 1)
        self.assertEqual(self.invoke("apply", approved=approved, status="applied")[0], 0)
        candidate = self.path.read_bytes()
        backup = self.backup(approved)
        backup_info = backup.stat()

        def backup_metadata(fd):
            return ["user.simulated"] if os.path.samestat(os.fstat(fd), backup_info) else []

        with patch.object(migration.os, "listxattr", side_effect=backup_metadata, create=True):
            self.assertEqual(self.invoke("rollback", approved=approved, status="invalid_backup")[0], 1)
        self.assertEqual(self.path.read_bytes(), candidate)
        self.assertEqual(backup.read_bytes(), data)

    def test_interrupted_backup_publication_retains_both_names(self):
        original = self.write_mapping()
        approved = self.preview()
        backup = self.backup(approved)
        pending = self.profile / f".{self.path.name}.simulated-interruption.tmp"
        pending.write_bytes(original)
        pending.chmod(0o600)
        os.link(pending, backup)
        self.assertEqual(self.invoke("apply", approved=approved, status="invalid_backup")[0], 1)
        self.assertTrue(os.path.samestat(pending.stat(), backup.stat()))
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(set(self.profile.iterdir()), {self.path, backup, pending})

    def test_post_replace_directory_fsync_failure_reports_unknown_durability(self):
        original = self.write_mapping()
        approved = self.preview()
        backup = self.backup(approved)
        fsync = os.fsync
        for action, before_sha, after_sha in (
            ("apply", approved["original_sha256"], approved["candidate_sha256"]),
            ("rollback", approved["candidate_sha256"], approved["original_sha256"]),
        ):
            def fail_after_replace(fd):
                if stat.S_ISDIR(os.fstat(fd).st_mode) and sha(self.path.read_bytes()) == after_sha:
                    raise OSError("simulated post-replace fsync failure")
                return fsync(fd)

            with self.subTest(action=action), patch.object(migration.os, "fsync", side_effect=fail_after_replace):
                self.assertEqual(sha(self.path.read_bytes()), before_sha)
                self.assertEqual(self.invoke(action, approved=approved, status="durability_unknown"),
                                 (1, {"status": "durability_unknown"}))
                self.assertEqual(sha(self.path.read_bytes()), after_sha)
                self.assertEqual(backup.read_bytes(), original)
                self.assertEqual(set(self.profile.iterdir()), {self.path, backup})
        self.assertEqual(self.path.read_bytes(), original)

    def test_failed_atomic_replace_leaves_original_and_private_backup(self):
        data = self.write_mapping()
        approved = self.preview()
        with patch.object(migration.os, "replace", side_effect=OSError("do not expose path or exception")):
            self.assertEqual(self.invoke("apply", approved=approved, status="filesystem_error")[0], 1)
        backup = self.backup(approved)
        self.assertEqual(self.path.read_bytes(), data)
        self.assertEqual(backup.read_bytes(), data)
        self.assertEqual(set(self.profile.iterdir()), {self.path, backup})
        inode = backup.stat().st_ino
        synced = []
        fsync, replace = os.fsync, os.replace

        def sync(fd):
            info = os.fstat(fd)
            synced.append(info.st_ino)
            if info.st_ino == inode:
                self.assertEqual(self.path.read_bytes(), data)
            return fsync(fd)

        def check_before_replace(*args, **kwargs):
            self.assertEqual(synced[:2], [inode, self.profile.stat().st_ino])
            return replace(*args, **kwargs)

        with patch.object(migration.os, "fsync", side_effect=sync), \
                patch.object(migration.os, "replace", side_effect=check_before_replace):
            self.assertEqual(self.invoke("apply", approved=approved, status="applied")[0], 0)
        self.assertEqual(backup.stat().st_ino, inode)

    def test_same_digest_path_replacement_after_backup_is_not_overwritten(self):
        data = self.write_mapping()
        approved = self.preview()
        backup_fn = migration._ensure_backup

        def swap(*args):
            backup_fn(*args)
            incoming = self.profile / "concurrently-replaced"
            incoming.write_bytes(data)
            incoming.chmod(0o640)
            incoming.replace(self.path)

        with patch.object(migration, "_ensure_backup", side_effect=swap):
            self.assertEqual(self.invoke("apply", approved=approved, status="file_changed")[0], 1)
        self.assertEqual(self.path.read_bytes(), data)
        self.assertEqual(self.backup(approved).read_bytes(), data)


if __name__ == "__main__":
    unittest.main()
