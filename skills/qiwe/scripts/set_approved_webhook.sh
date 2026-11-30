#!/usr/bin/env bash
# Invoked by qiwe-webhook-provider-callback-reviewed-command.sh with the URL on stdin.
set -euo pipefail
[[ $# == 0 ]]
exec /usr/bin/python3 -IB - 3<&0 <<'PY'
import http.client
import json
import os
import re
import stat
import sys


def register():
    with os.fdopen(3, "rb") as source:
        line = source.read(258)
    if not re.fullmatch(rb"https://qintopia\.cn/qiwe/webhook(?:/[A-Za-z0-9_-]{48,128})?\n", line):
        return False
    path = "/etc/qintopia/qiwe-provider.env"
    if os.environ.get("QINTOPIA_QIWE_PROVIDER_ENV_FILE") != path:
        return False
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), encoding="utf-8") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o027 or info.st_size > 8192:
            return False
        values = {}
        for row in source:
            key, equals, value = row.rstrip("\n").partition("=")
            if not equals or key in values or key not in ("QIWE_API_URL", "QIWE_TOKEN") or not value:
                return False
            values[key] = value
    if values.get("QIWE_API_URL") != "https://new.qiweapi.com/qiwe/api/qw/doApi":
        return False
    body = {"method": "/client/setCallback", "params": {
        "callbackUrl": line[:-1].decode("ascii"), "authType": "Authorization", "authSecret": "",
    }}
    conn = http.client.HTTPSConnection("new.qiweapi.com", timeout=8)
    try:
        conn.request("POST", "/qiwe/api/qw/doApi", json.dumps(body).encode(),
                     {"Content-Type": "application/json", "X-QIWEI-TOKEN": values["QIWE_TOKEN"]})
        response = conn.getresponse()
        raw = response.read(65537)
        if response.status != 200 or len(raw) > 65536:
            return False
        data = json.loads(raw)
        return isinstance(data, dict) and type(data.get("code")) is int and data["code"] == 0
    finally:
        conn.close()


try:
    ok = register()
except (OSError, ValueError, KeyError, http.client.HTTPException):
    ok = False
sys.exit(0 if ok else 1)
PY
