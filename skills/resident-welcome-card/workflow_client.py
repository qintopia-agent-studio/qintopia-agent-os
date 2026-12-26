"""Submit one authenticated intake event to the same socket used by Hermes."""

import argparse
import json
import os
import sys

from profile_access import request_host, private_file, unique_json, validate_turn


def submit(config, application_ref, event_ref):
    internal = os.environ.get("QINTOPIA_INTERNAL_CARD_ENABLE") == "1"
    if internal != (config.get("target") == "internal-auto") or (
            internal and (config.get("identity") != "intake" or config.get("mode") != "send_if_allowed")):
        return {"ok": False, "error": "not_authorized"}
    args = {"application_ref": application_ref, "mode": config.get("mode", "card_only")}
    if "target" in config:
        args["target"] = config["target"]
    turn = validate_turn({
        "platform": "workflow", "chat_type": "task", "chat_id": config["source"],
        "sender_id": config["runner"], "message_id": event_ref,
    })
    return request_host(args, config["identity"], turn, socket_path=config["socket"],
                        server_uid=config["server_uid"], credential_file=config["credential_file"])


def main():
    parser = argparse.ArgumentParser(description="Submit one verified welcome intake event")
    parser.add_argument("--config", required=True)
    parser.add_argument("--application-ref", required=True)
    parser.add_argument("--event-ref", required=True)
    args = parser.parse_args()
    try:
        result = submit(unique_json(private_file(args.config)), args.application_ref, args.event_ref)
    except (OSError, ValueError, KeyError, TypeError):
        result = {"ok": False, "error": "host_result_unconfirmed"}
    print(json.dumps(result))
    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    sys.exit(main())
