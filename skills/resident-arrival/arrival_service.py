"""Forward original archived cards; a missing card never invokes a renderer."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from datetime import date

import socket
from arrival_access import CHANNEL_SECONDS, ArrivalError, confirmed_receipt, peer_uid, qiwe_targets, unique_json

FIELDS = ("自我介绍", "你的家乡", "专业|职业", "兴趣爱好是", "您最期待在社区入住期间获得什么")
SENSITIVE = re.compile(
    r"(?:电话|手机|身份证|证件|护照|银行卡|支付宝|付款|支付|内部|备注|密码|微信|联系方式|https?://|www\.|@|"
    r"(?:\+?\d[\s()\-]*){7,}|\b\d{17}[\dXx]\b)", re.I)


def safe_text(value, limit=180):
    if not isinstance(value, str) or SENSITIVE.search(value) or any(not c.isprintable() and not c.isspace() for c in value):
        return ""
    text = " ".join(value.split())
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def public_name(material):
    alias = material.get("花名")
    raw = material.get("获准公开姓名") if alias == "" else alias
    return safe_text(raw) if isinstance(raw, str) and len(raw) <= 180 else ""


def compose(material, arrival_date):
    expected = date.fromisoformat(arrival_date)
    if expected.isoformat() != arrival_date:
        raise ArrivalError("arrival_date_required")
    fields = {key: safe_text(material.get(key)) for key in FIELDS}
    name = public_name(material) or "一位新伙伴"
    pieces = [f"{name}预计于{expected.year}年{expected.month}月{expected.day}日入住。"]
    for key, label in (("自我介绍", "自我介绍"), ("你的家乡", "家乡"), ("专业|职业", "专业／职业"),
                       ("兴趣爱好是", "兴趣爱好"), ("您最期待在社区入住期间获得什么", "入住期待")):
        if fields[key]:
            pieces.append(f"{label}：{fields[key]}")
    pieces.append("欢迎新伙伴，期待在社区相见。")
    return "\n".join(pieces)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class Ledger:
    def __init__(self, binary, environment):
        self.binary = Path(binary)
        if not self.binary.is_absolute() or not self.binary.is_file() or not os.access(self.binary, os.X_OK):
            raise ArrivalError("incomplete_configuration")
        self.environment = dict(environment)

    def step(self, operation, **data):
        try:
            proc = subprocess.run([str(self.binary), "resident-arrival-ledger"], cwd="/",
                                  input=json.dumps({"operation": operation, **data}, allow_nan=False).encode(),
                                  capture_output=True, timeout=30, env=self.environment, check=False)
            if proc.returncode or len(proc.stdout) > 65536:
                raise ArrivalError("ledger_unavailable")
            reply = json.loads(proc.stdout)
            if reply["ok"] is not True:
                raise ArrivalError(reply["error"])
            return reply["result"]
        except (OSError, subprocess.TimeoutExpired, KeyError, ValueError) as error:
            if isinstance(error, ArrivalError):
                raise
            raise ArrivalError("ledger_unavailable") from None


class BeforeCommit(Exception):
    """No group send has been authorized on this connection."""


class QiWeSender:
    def __init__(self, config):
        self.path = config["socket"]
        self.uid = config["server_uid"]
        self.routes = qiwe_targets(config)
        if (not os.path.isabs(self.path) or type(self.uid) is not int or self.uid <= 0 or self.uid == os.geteuid()):
            raise ArrivalError("incomplete_configuration")

    def target_binding(self, target, profile):
        return self.routes.get(target) if profile == "erhua" else None

    def manual_route(self, target):
        return None

    def _query(self, target, fields, failure, data=b""):
        namespace, chat = self.routes[target]
        query = {"target": target, "namespace": namespace, "chat": chat, **fields}
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(20)
                client.connect(self.path)
                if peer_uid(client) != self.uid:
                    raise PermissionError("gateway_identity_mismatch")
                client.sendall(json.dumps(query, ensure_ascii=False).encode() + b"\n" + data)
                with client.makefile("rb") as stream:
                    reply = unique_json(stream.readline(2048))
                if isinstance(reply, dict) and reply.get("target") == target:
                    return reply
        except (OSError, KeyError, ValueError, TypeError):
            pass
        raise ArrivalError(failure)

    def draft(self, target, phase, sample, about):
        req = {"phase": phase, "sample": sample, "about": about}
        reply = self._query(target, {"draft": req}, "draft_unavailable")
        if not isinstance(reply.get("draft"), str):
            raise ArrivalError("draft_unavailable")
        return reply["draft"]

    def member_observation(self, target, member_hash):
        reply = self._query(target, {"member_hash": member_hash}, "current_target_membership_required")
        if reply.get("member_hash") == member_hash and reply.get("observed"):
            return reply["observed"]
        raise ArrivalError("current_target_membership_required")

    def check_text(self, target, text):
        data = text.encode("utf-8")
        reply = self._query(target, {"check_text_size": len(data)}, "channel_not_committed", data)
        if reply != {"target": target, "checked_text": sha(data)}:
            raise ArrivalError("channel_not_committed")

    def deliver(self, target, part, content, attempt, content_hash, validate, *, paired_text=None):
        committing = False
        try:
            namespace, chat = self.routes[target]
            data = content.read_bytes() if part == "image" else content.encode("utf-8")
            if sha(data) != content_hash:
                raise ArrivalError("source_changed")
            header = {"target": target, "namespace": namespace, "chat": chat, "size": len(data),
                      "digest": content_hash, "part": part, "attempt": attempt}
            # Keep the caption off the provider's image request. Bind it to
            # this private frame even when only the missing image is due.
            caption = b""
            if part == "image":
                if paired_text is not None:
                    caption = paired_text.encode("utf-8")
                    if not 0 < len(caption) <= 32768:
                        raise ArrivalError("source_changed")
                header.update(media_checks=True, paired_size=len(caption), paired_digest=sha(caption))
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                # Per channel response. Host verification runs between reads.
                client.settimeout(CHANNEL_SECONDS + 5)
                client.connect(self.path)
                if peer_uid(client) != self.uid:
                    raise PermissionError("gateway_identity_mismatch")
                client.sendall(json.dumps(header).encode() + b"\n" + data + caption)
                with client.makefile("rb") as stream:
                    steps = ("stage", "cdn", "commit") if part == "image" else ("commit",)
                    for step in steps:
                        expected = {"ready": attempt, "digest": content_hash}
                        if part == "image":
                            expected["paired_digest"] = header["paired_digest"]
                        if step != "commit":
                            expected["media"] = step
                        if unique_json(stream.readline(1024)) != expected:
                            raise ArrivalError("source_changed")
                        validate()
                        # A media permission cannot commit a group message.
                        committing = step == "commit"
                        client.sendall(json.dumps({step: attempt}).encode() + b"\n")
                    reply = unique_json(stream.readline(1024))
                    if reply == {"not_sent": attempt, "digest": content_hash}:
                        raise BeforeCommit
                    if reply["attempt"] != attempt:
                        raise ValueError("mismatched_receipt")
                    return confirmed_receipt(reply["receipt"])
        except Exception as error:
            if committing:
                raise
            raise BeforeCommit from error


class ArrivalService:
    def __init__(self, ledger, provider, sender, scratch_dir, *, refresh_stale=False):
        self.ledger, self.provider, self.sender = ledger, provider, sender
        self.refresh_stale = refresh_stale
        self.scratch = Path(scratch_dir)
        if not self.scratch.is_absolute() or not self.scratch.is_dir() or self.scratch.is_symlink():
            raise ArrivalError("incomplete_configuration")
        info = self.scratch.stat()
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ArrivalError("incomplete_configuration")

    def context(self, case, grant):
        profile = grant()
        current = self.ledger.step("context", profile=profile, case_ref=case)
        grant(current["building"], current["target"])
        if self.sender.target_binding(current["target"], profile) != (current["namespace"], current["conversation"]):
            raise ArrivalError("target_not_authorized")
        if self.sender.manual_route(current["target"]) is not None:
            raise ArrivalError("target_not_authorized")
        return current

    def source(self, current):
        value = self.provider.arrival_material(current["record"])
        if (value["consent"] is not True or value["field_hash"] != current["field_hash"]
                or value["resource_sha256"] != current["resource_sha256"]):
            raise ArrivalError("source_changed")
        return value

    def reobserve(self, case_ref, grant):
        route = self.ledger.step("refresh_route", profile=grant(), case_ref=case_ref)
        profile = grant(route["building"], route["target"])
        result = self.ledger.step("refresh", profile=profile, case_ref=case_ref, basis_hash=route["basis_hash"])
        if result.get("refreshed") is not True:
            raise ArrivalError("pms_refresh_required")
        current = self.context(case_ref, grant)
        if current["basis_hash"] != result.get("basis_hash"):
            raise ArrivalError("source_changed")
        return current

    def process(self, case_ref, grant):
        reobserved = False
        try:
            current = self.context(case_ref, grant)
        except ArrivalError as error:
            if error.code != "pms_refresh_required" or not self.refresh_stale:
                raise
            current = self.reobserve(case_ref, grant)
            reobserved = True
        if any(s in ("sending", "unknown") for s in current["parts"].values()):
            return {"status": "unknown", "parts": current["parts"]}
        if all(current["parts"].get(p) == "sent" for p in ("text", "image")):
            return {"status": "complete", "parts": current["parts"]}
        if self.refresh_stale and not reobserved and current["parts"].get("text") != "sent":
            current = self.reobserve(case_ref, grant)
            reobserved = True
        verified_basis = current["basis_hash"] if reobserved else None
        source = self.source(current)
        for part in ("image", "text"):
            current = self.context(case_ref, grant)
            if (self.refresh_stale and not reobserved and part == "image" and current["card"] is not None
                    and current["parts"].get("text") == "sent" and current["parts"].get("image") in (None, "prepared")):
                current = self.reobserve(case_ref, grant)
                verified_basis = current["basis_hash"]
                reobserved = True
            if verified_basis is not None and current["basis_hash"] != verified_basis:
                raise ArrivalError("source_changed")
            if any(s in ("sending", "unknown") for s in current["parts"].values()):
                return {"status": "unknown", "parts": current["parts"]}
            if current["parts"].get(part) == "sent" or (part == "image" and current["card"] is None):
                continue
            if self.source(current) != source:
                raise ArrivalError("source_changed")
            with tempfile.TemporaryDirectory(prefix="arrival-", dir=self.scratch) as scratch:
                artifact = None
                if part == "image":
                    card = current["card"]
                    content = Path(scratch) / "verified.png"
                    token = self.provider.reconcile(current["record"], card["digest"], content, card["token_hash"])
                    if (not token or sha(token.encode()) != card["token_hash"] or not content.is_file()
                            or content.is_symlink() or not 8 < content.stat().st_size <= 10 * 1024 * 1024):
                        raise ArrivalError("card_readback_required")
                    raw = content.read_bytes()
                    if not raw.startswith(b"\x89PNG\r\n\x1a\n") or sha(raw) != card["digest"]:
                        raise ArrivalError("card_readback_required")
                    content_hash, artifact = card["digest"], card["artifact"]
                else:
                    content = compose(source["material"], current["arrival_date"])
                    content_hash = sha(content.encode())
                data = {"profile": grant(), "case_ref": case_ref, "part": part}
                started = self.ledger.step("begin", **data, basis_hash=current["basis_hash"],
                                           content_hash=content_hash, artifact=artifact)
                if started["status"] == "sent":
                    continue
                if started["status"] != "started":
                    return {"status": "unknown", "parts": current["parts"]}
                attempt = started["attempt"]
                try:
                    fresh = self.context(case_ref, grant)
                    if fresh["basis_hash"] != current["basis_hash"] or self.source(fresh) != source:
                        raise ArrivalError("source_changed")
                    grant(current["building"], current["target"])
                except Exception:
                    self.ledger.step("finish", **data, attempt=attempt, outcome="not_sent")
                    raise
                try:
                    receipt = self.sender(current["target"], part, content, attempt)
                    if not isinstance(receipt, str) or not receipt:
                        raise ValueError("missing_receipt")
                except Exception:
                    self.ledger.step("finish", **data, attempt=attempt, outcome="unknown")
                    return {"status": "unknown", "parts": {**current["parts"], part: "unknown"}}
                self.ledger.step("finish", **data, attempt=attempt, outcome="sent", receipt=sha(receipt.encode()))
        current = self.context(case_ref, grant)
        parts = current["parts"]
        status = "complete" if all(parts.get(p) == "sent" for p in ("image", "text")) else "awaiting_card"
        return {"status": status, "parts": parts}
