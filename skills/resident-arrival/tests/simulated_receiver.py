"""Local receiver for the two registered test conversations."""
import argparse
import json
from pathlib import Path
from uuid import uuid4


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--chat-id", choices=["synthetic-building-0", "synthetic-building-1"], required=True)
    parser.add_argument("--caption")
    parser.add_argument("--bypass-filter", action="store_true")
    parser.add_argument("--file", type=Path)
    parser.add_argument("image", nargs="?", type=Path)
    args = parser.parse_args()
    receipt = str(uuid4())
    if args.file is not None:
        assert args.bypass_filter and args.image is None and "预计于" in args.file.read_text()
        print(f"[wecom_delivery] sent chat_id={args.chat_id} message_id={receipt}")
    else:
        assert args.caption == "" and args.image.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        print(json.dumps({"ok": True, "chat_id": args.chat_id, "message_id": receipt}))


if __name__ == "__main__":
    main()
