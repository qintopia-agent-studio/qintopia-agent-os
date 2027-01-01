"""Forward original archived cards; a missing card never invokes a renderer."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import socket
import tempfile
from datetime import date

from arrival_access import CHANNEL_SECONDS, ArrivalError, RouteNotAuthorized, confirmed_receipt, peer_uid, qiwe_targets, unique_json, valid_template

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
                                  input=json.dumps({"operation": operation, **data}, allow_nan=False, ensure_ascii=False).encode(),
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

    def authorize(self, grant, current):
        # A profile can serve several buildings. A manual group turn cannot.
        # Use the pinned channel mapping even before a stale PMS read.
        binding = self.sender.target_binding(current["target"], grant())
        if not binding:
            raise RouteNotAuthorized("not_authorized")
        return grant(current["building"], current["target"], formal=current.get("phase") == "formal",
                     conversation=binding[1])

    def scoped_step(self, grant, operation, **data):
        route = grant.operator_route(self.sender)
        if route is not None:
            data["operator_route"] = route
        try:
            return self.ledger.step(operation, **data)
        except ArrivalError as error:
            if route is not None and error.code in ("case_or_route_not_ready", "permission_denied"):
                raise RouteNotAuthorized("not_authorized") from None
            raise

    def context(self, case, grant, phase=None, *, part=None, attempt=None, selection=None):
        profile = grant()
        current = self.scoped_step(grant, "context", profile=profile, case_ref=case, phase=phase,
                                   part=part, attempt=attempt, archive_selection=selection)
        if phase and current.get("phase", "preview") != phase:
            raise ArrivalError("arrival_phase_conflict")
        self.authorize(grant, current)
        if self.sender.target_binding(current["target"], profile) != (current["namespace"], current["conversation"]):
            raise ArrivalError("target_not_authorized")
        if self.sender.manual_route(current["target"]) is not None:
            raise ArrivalError("target_not_authorized")
        if selection is not None:
            current["archive_selection"] = selection
        return current

    def current_material(self, current, card_name=None):
        value = self.provider.arrival_material(current["record"], formal=current.get("phase") == "formal" or bool(current.get("writing")),
                                               card_name=card_name)
        if (value["consent"] is not True or value["field_hash"] != current["field_hash"]
                or value["resource_sha256"] != current["resource_sha256"]):
            raise ArrivalError("source_changed")
        return value

    def read_application(self, current, *, recheck=False):
        # First access requires consent before reading attachment references.
        # For a previously authorized send, observe consent last so withdrawal
        # during the attachment read cannot be hidden by an older snapshot.
        if not recheck:
            self.current_material(current)
        try:
            card_name, attachments = self.provider.arrival_attachments(current["record"])
        except Exception:
            raise ArrivalError("card_readback_required") from None
        if not isinstance(attachments, list) or any(not isinstance(t, str) for t in attachments):
            raise ArrivalError("card_readback_required")
        value = self.current_material(current, card_name)
        attachments = sorted(attachments)
        if value.get("attachment_hashes") != attachments:
            raise ArrivalError("card_readback_required")
        return value, attachments

    def source(self, current, *, recheck=False):
        value, attachments = self.read_application(current, recheck=recheck)
        selection = current.get("archive_selection")
        if selection and (selection["material"] != value.get("card_material")
                          or selection["attachments"] != attachments):
            raise ArrivalError("source_changed")
        card = current["card"]
        if (card is None and attachments) or (card is not None and
                (not card.get("token_hash") or attachments.count(card["token_hash"]) != 1)):
            raise ArrivalError("card_readback_required")
        if card and card.get("material") and card["material"] != value.get("card_material"):
            raise ArrivalError("source_changed")
        return value

    def verified_card(self, current, scratch):
        card = current["card"]
        content = Path(scratch) / "verified.png"
        token = self.provider.reconcile(current["record"], card["digest"], content, card["token_hash"])
        if (not token or sha(token.encode()) != card["token_hash"] or not content.is_file()
                or content.is_symlink() or not 8 < content.stat().st_size <= 10 * 1024 * 1024):
            raise ArrivalError("card_readback_required")
        raw = content.read_bytes()
        if not raw.startswith(b"\x89PNG\r\n\x1a\n") or sha(raw) != card["digest"]:
            raise ArrivalError("card_readback_required")
        return content

    def refreshable(self, error, formal):
        return self.refresh_stale and (
            error.code == "pms_refresh_required" or
            (error.code == "member_refresh_required" and formal is not None and isinstance(self.sender, QiWeSender))
        )

    def before_claim(self, grant, expected, action, *, source=None, formal=None):
        # Retry only an explicit rejection before a claim. A lost reply,
        # an issued attempt or an external send must never be replayed here.
        try:
            return action()
        except ArrivalError as error:
            if not self.refreshable(error, formal):
                raise
        phase = expected.get("phase", "preview")
        self.authorize(grant, expected)
        fresh = self.reobserve(expected["case_ref"], grant, phase, expected.get("archive_selection"))
        if (fresh["basis_hash"] != expected["basis_hash"] or fresh["parts"] != expected["parts"]
                or fresh.get("destination") != expected.get("destination")):
            raise ArrivalError("source_changed")
        # A slow preparation can age both the PMS and the membership
        # observations. A refresh cannot silently replace the approved pair.
        if source is not None and self.source(fresh, recheck=True) != source:
            raise ArrivalError("source_changed")
        if formal and self.prepare_formal(fresh, grant, source) != formal:
            raise ArrivalError("source_changed")
        return action()

    def reobserve(self, case_ref, grant, phase=None, selection=None):
        route = self.scoped_step(grant, "refresh_route", profile=grant(), case_ref=case_ref, phase=phase)
        profile = self.authorize(grant, route)
        phase = route["phase"]
        result = self.scoped_step(grant, "refresh", profile=profile, case_ref=case_ref, phase=phase,
                                  basis_hash=route["basis_hash"], archive_selection=selection)
        if result.get("refreshed") is not True:
            raise ArrivalError("pms_refresh_required")
        current = self.context(case_ref, grant, phase, selection=selection)
        if current["basis_hash"] != result.get("basis_hash"):
            raise ArrivalError("source_changed")
        return current

    def prepare_copy(self, current, grant, source):
        plan = current["writing"]
        phase = current["phase"]
        name = public_name(source["material"]) or ("新伙伴" if phase == "formal" else "一位新伙伴")
        arrival, about = "已经入住", ""
        if phase == "preview":
            day = date.fromisoformat(current["arrival_date"])
            arrival = f"预计于{day.year}年{day.month}月{day.day}日入住"
            about = " ".join(filter(None, (safe_text(source["material"].get(key)) for key in FIELDS)))
        template = plan.get("template")
        if template is None:
            self.authorize(grant, current)
            template = self.sender.draft(current["target"], phase, plan.get("sample"), bool(about))
        if not valid_template(template) or ("{about}" in template) != bool(about):
            raise ArrivalError("draft_unavailable")
        # Substitution is a single pass: a resident's input is never a command
        # or a second template. Only the three public holes are recognized.
        text = template.format(name=name, arrival=arrival, about=about)
        digest = sha(text.encode())
        if SENSITIVE.search(text) or len(text.encode()) > 8192:
            raise ArrivalError("source_changed")
        if plan.get("template") is not None:
            if plan.get("hash") != digest:
                raise ArrivalError("source_changed")
            return text
        if self.source(current, recheck=True) != source:
            raise ArrivalError("source_changed")
        saved = self.before_claim(grant, current, lambda: self.scoped_step(
            grant, "save_draft", profile=self.authorize(grant, current), case_ref=current["case_ref"],
            phase=phase, basis_hash=current["basis_hash"], display_name=name, draft=template,
            verification_fields=source["verification_fields"], content_hash=digest,
            archive_selection=current.get("archive_selection")), source=source)
        if saved.get("hash") != digest:
            raise ArrivalError("source_changed")
        return text

    def prepare_formal(self, current, grant, source):
        name = public_name(source["material"]) or "新伙伴"
        observed = None
        if isinstance(self.sender, QiWeSender):
            self.authorize(grant, current)
            observed = self.sender.member_observation(current["target"], current["member"]["hash"])
        result = self.scoped_step(grant, "prepare_formal", profile=self.authorize(grant, current), case_ref=current["case_ref"],
                                  phase="formal", basis_hash=current["basis_hash"], display_name=name, member_observed_at=observed,
                                  verification_fields=source["verification_fields"], archive_selection=current.get("archive_selection"))
        if result.get("status") == "awaiting_approval":
            return None
        if (result.get("status") != "ready" or not result.get("proof_hash") or not result.get("text")
                or SENSITIVE.search(result["text"])):
            raise ArrivalError("source_changed")
        return {"display_name": name, "proof_hash": result["proof_hash"], "text": result["text"]}

    def process(self, case_ref, grant):
        result = self._phase(case_ref, grant)
        # At most two distinct stages, never repeat an uncertain first stage.
        if result.pop("formal_due", False) and result["status"] == "complete":
            formal = self._phase(case_ref, grant, "formal", completed_preview=result)
            if formal.get("formal_status"):
                return formal
            # A worker can take the formal claim immediately after our
            # preview receipt. Report only the phase we actually finished.
            if not grant.worker and "sending" in formal["parts"].values() and "unknown" not in formal["parts"].values():
                return result
            result = formal
            result.pop("formal_due", None)
        return result

    def initial_context(self, case_ref, grant, phase):
        try:
            current = self.context(case_ref, grant, phase)
        except ArrivalError as error:
            if error.code != "pms_refresh_required" or not self.refresh_stale:
                raise
            return self.reobserve(case_ref, grant, phase)
        parts = current["parts"]
        if (self.refresh_stale and not any(s in ("sending", "unknown") for s in parts.values())
                and (parts.get("text") != "sent" or (current["card"] and parts.get("image") != "sent"))):
            return self.reobserve(case_ref, grant, current.get("phase", "preview"))
        return current

    def _phase(self, case_ref, grant, phase=None, *, completed_preview=None):
        try:
            current = self.initial_context(case_ref, grant, phase)
        except ArrivalError as error:
            # Only the initial lookup can be reported as pending. Never mask
            # a later attempt, unknown receipt, revoked grant or route change.
            if (completed_preview and phase == "formal" and not grant.worker
                    and error.code == "current_target_membership_required"):
                route = grant.operator_route(self.sender)
                if not route:
                    raise
                grant(route["building"], route["target"], formal=True, conversation=route["conversation"])
                return {**completed_preview, "formal_status": "membership_pending"}
            raise
        phase = current.get("phase", "preview")
        if any(s in ("sending", "unknown") for s in current["parts"].values()):
            return {"phase": phase, "status": "unknown", "parts": current["parts"]}
        if all(current["parts"].get(p) == "sent" for p in ("text", "image")):
            return {"phase": phase, "status": "complete", "parts": current["parts"]}
        selection = None
        if current["card"] == {"selection_required": True}:
            # Only the host reads these fields. Do not choose the newest
            # upload, or mistake a removed attachment for an empty row.
            material, attachments = self.read_application(current)
            if not material.get("card_material") or not attachments:
                raise ArrivalError("card_readback_required")
            selection = {"material": material["card_material"], "attachments": attachments}
            matched = self.before_claim(grant, current, lambda: self.context(case_ref, grant, phase, selection=selection))
            if matched["destination"] != current["destination"] or matched["record"] != current["record"]:
                raise ArrivalError("source_changed")
            current = matched
        source = self.source(current)
        card = current["card"]
        if card and card.get("archive_work"):
            with tempfile.TemporaryDirectory(prefix="arrival-", dir=self.scratch) as scratch:
                self.verified_card(current, scratch)
                if self.source(current) != source:
                    raise ArrivalError("source_changed")
                link = self.before_claim(grant, current, lambda: self.scoped_step(
                    grant, "associate", profile=self.authorize(grant, current), case_ref=case_ref, phase=phase,
                    basis_hash=current["basis_hash"], content_hash=card["digest"], proof_hash=card["token_hash"],
                    archive_selection=selection))
            linked = self.context(case_ref, grant, phase, selection=selection)
            if (not linked["card"] or linked["card"]["artifact"] != link["artifact"]
                    or linked["card"]["digest"] != card["digest"] or linked["card"]["token_hash"] != card["token_hash"]
                    or linked["destination"] != current["destination"] or self.source(linked) != source):
                raise ArrivalError("source_changed")
            current = linked
        formal = message = None
        if phase == "formal" and not current["card"]:
            return {"phase": phase, "status": "awaiting_card", "parts": current["parts"]}
        if current.get("writing") and current["parts"].get("text") != "sent":
            message = self.prepare_copy(current, grant, source)
        if phase == "formal":
            formal = self.before_claim(grant, current, lambda: self.prepare_formal(current, grant, source))
            if formal is None:
                return {"phase": phase, "status": "awaiting_approval", "parts": current["parts"]}
            if message is not None and message != formal["text"]:
                raise ArrivalError("source_changed")
        verified_basis = current["basis_hash"]
        for part in ("image", "text"):
            current = self.before_claim(grant, current, lambda: self.context(
                case_ref, grant, phase, selection=selection), source=source, formal=formal)
            if current["basis_hash"] != verified_basis:
                raise ArrivalError("source_changed")
            if any(s in ("sending", "unknown") for s in current["parts"].values()):
                return {"phase": phase, "status": "unknown", "parts": current["parts"]}
            if current["parts"].get(part) == "sent" or (part == "image" and current["card"] is None):
                continue
            if self.source(current) != source:
                raise ArrivalError("source_changed")
            # The card receipt pins the approved pair. Do not claim it if
            # the account already cannot send the pending text unchanged.
            paired = part == "image" and current["parts"].get("text") != "sent" and isinstance(self.sender, QiWeSender)
            if message is None and (paired or part == "text"):
                message = formal["text"] if formal else compose(source["material"], current["arrival_date"])
            if paired:
                self.authorize(grant, current)
                self.sender.check_text(current["target"], message)
            with tempfile.TemporaryDirectory(prefix="arrival-", dir=self.scratch) as scratch:
                artifact = None
                if part == "image":
                    content = self.verified_card(current, scratch)
                    content_hash, artifact = current["card"]["digest"], current["card"]["artifact"]
                else:
                    content = message
                    content_hash = sha(content.encode())
                data = {"profile": self.authorize(grant, current), "case_ref": case_ref, "part": part, "phase": phase}
                proof = {"display_name": formal["display_name"], "proof_hash": formal["proof_hash"],
                         "verification_fields": source["verification_fields"]} if formal else {}
                if not formal and message is not None and current.get("writing"):
                    proof["proof_hash"] = sha(message.encode())
                started = self.before_claim(grant, current, lambda: self.scoped_step(
                    grant, "begin", **data, **proof, basis_hash=current["basis_hash"],
                    content_hash=content_hash, artifact=artifact, archive_selection=selection),
                    source=source, formal=formal)
                if started["status"] == "sent":
                    continue
                if started["status"] != "started":
                    return {"phase": phase, "status": "unknown", "parts": current["parts"]}
                attempt = started["attempt"]

                def current_attempt():
                    fresh = self.context(case_ref, grant, phase, part=part, attempt=attempt, selection=selection)
                    if fresh["basis_hash"] != current["basis_hash"]:
                        raise ArrivalError("source_changed")
                    return fresh

                def check_pair(fresh=None):
                    if fresh is None:
                        fresh = current_attempt()
                    if formal and self.prepare_formal(fresh, grant, source) != formal:
                        raise ArrivalError("source_changed")
                    if paired:
                        self.sender.check_text(fresh["target"], message)
                    return fresh

                def check_final(fresh):
                    if self.source(fresh, recheck=True) != source:
                        raise ArrivalError("source_changed")
                    # After the final remote read, bind this attempt to the
                    # current ledger. No more roster or Feishu requests.
                    if formal:
                        checked = self.scoped_step(grant, "verify_formal", **data, **proof, attempt=attempt,
                                                   basis_hash=verified_basis, archive_selection=selection)
                        if checked.get("verified") is not True:
                            raise ArrivalError("source_changed")
                    elif isinstance(self.sender, QiWeSender):
                        current_attempt()
                    self.authorize(grant, fresh)

                def refresh_attempt():
                    self.authorize(grant, current)
                    refreshed = self.scoped_step(grant, "refresh", **data, attempt=attempt,
                                                 basis_hash=verified_basis, archive_selection=selection)
                    if refreshed.get("refreshed") is not True or refreshed.get("basis_hash") != verified_basis:
                        raise ArrivalError("source_changed")

                def validate():
                    try:
                        fresh = check_pair()
                    except ArrivalError as error:
                        if error.code != "pms_refresh_required" or not self.refresh_stale:
                            raise
                        refresh_attempt()
                        fresh = check_pair()
                    try:
                        check_final(fresh)
                    except ArrivalError as error:
                        if not self.refreshable(error, formal):
                            raise
                        # Either observation can age while refreshing the other.
                        # Keep the original attempt and approved pair. Missing or
                        # revoked membership never enters this bounded retry.
                        refresh_attempt()
                        check_pair(fresh)
                        check_final(fresh)

                try:
                    validate()
                except Exception:
                    self.ledger.step("finish", **data, attempt=attempt, outcome="not_sent")
                    raise
                try:
                    if isinstance(self.sender, QiWeSender):
                        receipt = self.sender.deliver(current["target"], part, content, attempt, content_hash,
                                                      validate, paired_text=message if paired else None)
                    else:
                        receipt = self.sender(current["target"], part, content, attempt)
                    if not isinstance(receipt, str) or not receipt:
                        raise ValueError("missing_receipt")
                except BeforeCommit as error:
                    self.ledger.step("finish", **data, attempt=attempt, outcome="not_sent")
                    raise ArrivalError("channel_not_committed") from error
                except Exception:
                    self.ledger.step("finish", **data, attempt=attempt, outcome="unknown")
                    return {"phase": phase, "status": "unknown", "parts": {**current["parts"], part: "unknown"}}
                finished = self.ledger.step("finish", **data, attempt=attempt, outcome="sent", receipt=sha(receipt.encode()))
                if finished.get("status") == "unknown":
                    return {"phase": phase, "status": "unknown", "parts": {**current["parts"], part: "unknown"}}
                if finished.get("status") != "sent":
                    raise ArrivalError("ledger_unavailable")
                # Sent parts are terminal. Once this receipt completes a
                # preview, another worker may already own the formal phase.
                current = {**current, "parts": {**current["parts"], part: "sent"}}
                if part == "text" or current["parts"].get("text") == "sent":
                    break
        else:
            current = self.before_claim(grant, current, lambda: self.context(case_ref, grant, phase, selection=selection))
        parts = current["parts"]
        status = "complete" if all(parts.get(p) == "sent" for p in ("image", "text")) else "awaiting_card"
        formal_due = phase == "preview" and current.get("formal_due", False)
        if formal_due and status == "complete" and not grant.worker:
            # A manual caller may only have the preview route. Keep its
            # confirmed receipt instead of attempting an unauthorized second
            # phase. Never convert a later send failure into preview success.
            try:
                self.authorize(grant, {**current, "phase": "formal"})
            except RouteNotAuthorized:
                self.authorize(grant, current)
                formal_due = False
        return {"phase": phase, "status": status, "parts": parts, "formal_due": formal_due}
