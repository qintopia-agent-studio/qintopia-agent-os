"""Reviewed host binding; never accept a recipient or identity from an event or CLI."""

import hashlib
import json
import os
import re
import stat
from pathlib import Path

GROUPS = {"erhua": "秦托邦的小伙伴（新）", "anan": "全村人运营团队"}
# SHA-256 of the UTF-8 QiWe destination from the historical community group mapping in
# docs/plans/active/hermes-cron-migration/task-6-erhua-activity-recruitment.md.
# This pin restricts destinations; it is NOT evidence of present identity or send authority.
COMMUNITY_SHA256 = "caf06b308f8781cb0345ac0afcc728114005eb027028c143189af4185db740d7"
OPERATIONS_SHA256 = 'eac1b623dc0b7dab60e1a60f70439f6eef5f8a063db9bf384aa692a7c764e108'
WRAPPER = 'fireplace_notice.py'
ROUTES = Path("/etc/qintopia-tuya-sensors/alarm-routes.json")
HOME = Path("/home/ubuntu")
PROFILE = HOME / ".hermes/profiles/erhua"


class Unavailable(ValueError):
    pass


def fixed_community(target):
    return isinstance(target, str) and hashlib.sha256(target.encode()).hexdigest() == COMMUNITY_SHA256


def resolve(profile, now):
    if profile not in GROUPS:
        raise Unavailable('unknown profile')
    directory = PROFILE if profile == 'erhua' else HOME / '.hermes/profiles/anan'
    expected = COMMUNITY_SHA256 if profile == 'erhua' else OPERATIONS_SHA256
    try:
        fd = os.open(ROUTES, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as file:
            meta = os.fstat(file.fileno())
            if not stat.S_ISREG(meta.st_mode) or meta.st_uid != 0 or meta.st_mode & 0o022:
                raise Unavailable("untrusted host binding")
            row = json.load(file)[profile]
        if (row["profile"] != profile or row["group"] != GROUPS[profile] or not isinstance(row['target'], str)
                or hashlib.sha256(row['target'].encode()).hexdigest() != expected
                or row["proactive_verified"] is not True or type(row["expires"]) is not int
                or not now < row["expires"] <= 2**63-1 or directory.resolve() != directory):
            raise Unavailable("invalid or expired host binding")
        if profile == 'anan':
            script = directory / 'scripts' / WRAPPER
            if (script.resolve() != script or script.read_bytes() != Path(__file__).with_name(WRAPPER).read_bytes()):
                raise Unavailable('unverified one-shot script')
        # A reviewed account/config change requires a new proof and local grant.
        for name, field in ((".env", "env_sha256"), ("config.yaml", "config_sha256")):
            if hashlib.sha256((directory / name).read_bytes()).hexdigest() != row[field]:
                raise Unavailable("profile no longer matches verified identity")
        return hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest(), row["expires"], row["target"]
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise Unavailable("verified proactive binding unavailable") from exc


def message_id(profile, value):
    """Only a protocol identifier, never a raw diagnostic, address or envelope."""
    if type(value) is int and 0 < value <= 2**64 - 1:
        return str(value)
    if type(value) is not str:
        return None
    if profile == 'erhua' and re.fullmatch(r'[1-9][0-9]{0,19}', value) and int(value) < 2**64:
        return value
    if profile == 'anan' and re.fullmatch(r'[a-zA-Z0-9_-]{1,128}', value):
        return value
