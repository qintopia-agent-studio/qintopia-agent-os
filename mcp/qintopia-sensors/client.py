#!/usr/bin/python3 -I
"""Query the shared, local Tuya readings service."""

import argparse
import json
import os
import socket
import sys
from pathlib import Path


def history_token():
    filename = os.environ.get("QINTOPIA_SENSOR_HISTORY_TOKEN_FILE")
    directory = os.environ.get("CREDENTIALS_DIRECTORY")
    if not filename and not directory:
        return ""
    path = Path(filename) if filename else Path(directory) / "sensor-history-token"
    try:
        with path.open("rb") as credential:
            raw = credential.read(67)
        return raw.strip().decode("ascii") if len(raw) < 67 else ""
    except (OSError, UnicodeError):
        return ""


def main(socket_path="/run/qintopia-tuya-sensors.sock"):
    cli = argparse.ArgumentParser(description="秦托邦各区域的最新设备读数")
    commands = cli.add_subparsers(dest="op", required=True)
    commands.add_parser("list", help="显示区域与设备")
    read = commands.add_parser("read", help="查询最近上报值")
    group = read.add_mutually_exclusive_group(required=True)
    group.add_argument("target", nargs="?", help="区域或设备名称")
    group.add_argument("--all", action="store_true", help="查询所有已登记设备")
    history = commands.add_parser("history", help="查询北京自然日内多个区域的实际温湿度上报")
    history.add_argument("--date", required=True)
    history.add_argument("--at")
    history.add_argument("areas", nargs="+")
    chart = commands.add_parser("chart", help="取回本机刚从历史库生成的回复图片")
    chart.add_argument("digest")
    args = cli.parse_args()
    request = {"op": args.op}
    if args.op in ("history", "chart"):
        request["history_token"] = history_token()
    if args.op == "chart":
        request["digest"] = args.digest
    if args.op == "history":
        request.update(areas=args.areas, date=args.date, at=args.at)
    if args.op == "read":
        if args.target is None:
            request["all"] = True
        else:
            request["target"] = args.target
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(90)
            connection.connect(socket_path)
            connection.sendall(json.dumps(request, ensure_ascii=False).encode() + b"\n")
            with connection.makefile("rb") as stream:
                data = json.loads(stream.readline(8 * 1024 * 1024))
        if not isinstance(data, dict) or "ok" not in data:
            raise ValueError
    except (OSError, ValueError):
        data = {"ok": False, "error": "本机传感器查询服务暂不可用。"}
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0 if data["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
