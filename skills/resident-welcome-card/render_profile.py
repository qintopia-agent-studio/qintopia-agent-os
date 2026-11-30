"""Render one reviewed Profile's grant and gateway drop-in, without changing any live configuration."""

import argparse
import json
import os
from pathlib import Path
import tempfile

from profile_access import APPLICATION, PROFILE, TOKEN, identifier, private_file, unique_json


def render(profile, subjects, credential):
    if not PROFILE.fullmatch(profile):
        raise ValueError("unknown_profile_template")
    template = unique_json((Path(__file__).resolve().parent / "profiles" / (profile + ".json")).read_bytes())
    if (template.get("profile") != profile or template["restart_target"] != "hermes-" + profile
            or template["gateway_unit"] != "hermes-gateway-" + profile + ".service"
            or template["application_scope"] != "assigned_work" or template["delivery"] not in ("card_only", "conditional")):
        raise ValueError("invalid_profile_template")
    if not isinstance(subjects, dict) or set(subjects) != {"peer_uid", "server_uid", "token_sha256", "operators"}:
        raise ValueError("invalid_subjects")
    if any(type(subjects[key]) != int or subjects[key] <= 0 for key in ("peer_uid", "server_uid")):
        raise ValueError("invalid_service_uid")
    if not isinstance(subjects["token_sha256"], str) or not TOKEN.fullmatch(subjects["token_sha256"]):
        raise ValueError("invalid_credential_digest")
    operators = subjects["operators"]
    if not isinstance(operators, list) or not operators:
        raise ValueError("reviewed_operators_required")
    for rule in operators:
        if (not isinstance(rule, dict)
                or set(rule) - {"manual_delivery"} != {"platform", "chat_type", "chat_id", "sender_id", "applications", "send_targets"}):
            raise ValueError("invalid_operator")
        if (rule["platform"] not in ("wecom", "qiwe") or rule["chat_type"] not in ("direct", "group")
                or not all(identifier(rule[key]) for key in ("sender_id", "chat_id"))):
            raise ValueError("invalid_operator")
        refs = rule["applications"]
        targets = rule["send_targets"]
        if targets and "manual_delivery" not in rule:
            raise ValueError("manual_delivery_required_for_cohort")
        if "manual_delivery" in rule and (rule["manual_delivery"] not in ("operations", "requested_media")
                or len(targets) != 1 or (rule["manual_delivery"] == "requested_media" and rule["chat_type"] != "group")):
            raise ValueError("invalid_manual_delivery")
        if (not isinstance(refs, list) or not refs or
                not all(isinstance(ref, str) and (ref == "*" or APPLICATION.fullmatch(ref)) for ref in refs)):
            raise ValueError("invalid_application_limit")
        if (not isinstance(targets, list) or not all(identifier(t) and len(t) <= 80 for t in targets)
                or (targets and template["delivery"] == "card_only")):
            raise ValueError("unapproved_targets")
    binding = {key: subjects[key] for key in ("peer_uid", "token_sha256", "operators")}
    binding.update(application_scope=template["application_scope"], delivery=template["delivery"])
    env = {"QINTOPIA_WELCOME_CARD_TOOL_ENABLE": "1", "QINTOPIA_WELCOME_CARD_SOCKET": "/run/qintopia-welcome-card/service.sock",
           "QINTOPIA_WELCOME_CARD_SERVER_UID": str(subjects["server_uid"]),
           "QINTOPIA_WELCOME_CARD_CREDENTIAL_FILE": str(credential), "QINTOPIA_WELCOME_CARD_DELIVERY": template["delivery"]}
    dropin = "[Service]\n" + "".join(f"Environment={key}={value}\n" for key, value in env.items())
    return {"profiles": {profile: binding}}, dropin


def output(path, data):
    # Directory is new and private; no existing Profile state may be overwritten.
    with path.open("x", encoding="utf-8") as stream:
        stream.write(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--subjects", required=True, help="Absolute path of the private, owner-reviewed subjects JSON")
    parser.add_argument("--output-dir", type=Path, help="Create a new 0700 directory, or omit to preflight only")
    args = parser.parse_args()
    if not PROFILE.fullmatch(args.profile):
        parser.error("invalid profile")
    credential = Path("/etc/qintopia/welcome-card/profiles") / args.profile / "credential"
    try:
        grant, dropin = render(args.profile, unique_json(private_file(args.subjects)), credential)
        if args.output_dir:
            os.umask(0o077)
            if args.output_dir.exists() or args.output_dir.is_symlink():
                raise ValueError("destination_must_be_new")
            with tempfile.TemporaryDirectory(dir=args.output_dir.parent) as scratch:
                staged = Path(scratch) / "binding"
                staged.mkdir(mode=0o700)
                output(staged / "grant.json", json.dumps(grant, ensure_ascii=False, indent=2) + "\n")
                output(staged / "gateway.conf", dropin)
                staged.rename(args.output_dir)
        print("reviewed Profile binding validated")
    except (OSError, TypeError, ValueError, KeyError):
        parser.exit(1, "Profile binding preflight failed\n")


if __name__ == "__main__":
    main()
