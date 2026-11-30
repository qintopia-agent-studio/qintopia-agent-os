"""Native chart replies for a verified inbound QiWe turn using the async CDN protocol."""

import asyncio
import base64
import contextvars
import hashlib
import json
import os
import re
import time
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlsplit


MAX_IMAGE = 4 * 1024 * 1024
reply_event = contextvars.ContextVar("qiwe_sensor_history_reply_event", default=None)


def chart_digest(path):
    file = Path(path)
    home = Path(os.getenv("HERMES_HOME") or Path.home() / ".hermes")
    if file.parent != home / "cache" / "images" / "sensor-history" or not re.fullmatch(
        r"[a-f0-9]{64}\.jpg", file.name
    ):
        return None
    return file.stem


async def trusted_chart(digest):
    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("invalid_chart_digest")
    command = ["/usr/local/bin/qintopia-sensors", "chart", digest]
    child_env = None
    if os.getenv("QIWE_SENSOR_HISTORY_GROUP_READER") == "1":
        uid = os.getuid()
        if uid == 0 or uid != os.geteuid():
            raise ValueError("chart_reader_identity")
        command = [
            "/usr/bin/sudo",
            "-n",
            "-u",
            f"#{uid}",
            "-g",
            "qt-history-erhua",
            "--",
            "/usr/bin/setpriv",
            "--no-new-privs",
            "/usr/bin/env",
            "-i",
            "QINTOPIA_SENSOR_HISTORY_TOKEN_FILE=/etc/qintopia-tuya-sensors/history-profile-credentials/erhua.token",
            *command,
        ]
        child_env = {"PATH": "/usr/bin:/bin"}
    proc = await asyncio.create_subprocess_exec(
        *command,
        env=child_env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 15)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    result = json.loads(out)
    if not result.get("ok"):
        raise ValueError("chart_expired")
    data = base64.b64decode(result["chart_jpeg"], validate=True)
    if not 0 < len(data) <= MAX_IMAGE or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("chart_identity")
    return data


def upload_image(chart):
    # Each transfer gets its own checksum, including when two chats request the same plot.
    # A JPEG comment has no effect on the decoded pixels.
    nonce = os.urandom(32)
    if not chart.startswith(b"\xff\xd8") or not chart.endswith(b"\xff\xd9"):
        raise ValueError("invalid_chart_jpeg")
    data = (
        chart[:-2]
        + b"\xff\xfe"
        + (len(nonce) + 2).to_bytes(2, "big")
        + nonce
        + chart[-2:]
    )
    if len(data) > MAX_IMAGE:
        raise ValueError("chart_too_large")
    return data


def https(url):
    u = urlsplit(url)
    if (
        u.scheme != "https"
        or not u.hostname
        or u.username
        or u.password
        or u.fragment
        or u.port not in (None, 443)
    ):
        raise ValueError("invalid_media_origin")
    return u


async def response_bytes(response, limit):
    response.raise_for_status()
    if response.status != 200:
        raise ValueError("provider_status")
    data = bytearray()
    async for chunk in response.content.iter_chunked(65536):
        data.extend(chunk)
        if len(data) > limit:
            raise ValueError("response_limit")
    return bytes(data)


async def post(http, url, token, **kwargs):
    async with http.post(
        url, headers={"x-qiwei-token": token}, allow_redirects=False, **kwargs
    ) as resp:
        result = json.loads(await response_bytes(resp, 65536))
    if (
        type(result.get("code")) is not int
        or result["code"] != 0
        or not isinstance(result.get("data"), dict)
    ):
        raise ValueError("provider_rejected")
    return result["data"]


class ChartReplies:
    def __init__(self):
        self.recent = OrderedDict()
        self.pending = {}
        self._registration = None

    @property
    def registration(self):
        if self._registration is None:
            self._registration = asyncio.Lock()
        return self._registration

    def awaiting_callback(self):
        return bool(self.pending) or (
            self._registration is not None and self._registration.locked()
        )

    @staticmethod
    def enabled():
        return os.getenv("QIWE_SENSOR_HISTORY_REPLIES") in ("1", "private")

    def remember(self, event, chat, kind):
        if self.enabled():
            self.recent[event] = (chat, kind, time.monotonic() + 1800)
            self.recent.move_to_end(event)
            while len(self.recent) > 1024:
                self.recent.popitem(last=False)

    def allowed(self, adapter, event, chat):
        item = self.recent.get(event)
        q = adapter.qiwe
        if not (
            self.enabled()
            and item
            and item[0] == chat
            and item[2] > time.monotonic()
            and q.send_enabled
            and q.webhook_auth_required
            and q.webhook_auth_token
            and q.token
            and q.guid
        ):
            return False
        if item[1] == "group":
            return os.getenv(
                "QIWE_SENSOR_HISTORY_REPLIES"
            ) == "1" and chat in os.getenv(
                "QIWE_SENSOR_HISTORY_REPLY_GROUPS", ""
            ).split(",")
        return (
            item[1] == "direct"
            and q.direct_enabled
            and (q.direct_allow_all or chat in q.direct_allowed_users)
        )

    async def callback(self, envelope):
        # Registration and the callback may reach the gateway in either network order.
        async with self.registration:
            outer = {k.lower(): v for k, v in envelope.items()}
            for row in outer.get("data", []):
                event = {k.lower(): v for k, v in row.items()}
                pending = self.pending.get(event.get("requestid"))
                if not pending:
                    continue
                waiting, md5, size, filename, guid = pending
                fields = {k.lower(): v for k, v in event["msgdata"].items()}
                if (
                    not waiting.done()
                    and event.get("guid", outer.get("guid", guid)) == guid
                    and fields.get("filename", filename) == filename
                    and str(fields.get("filemd5", "")).lower() == md5
                    and str(fields.get("filesize", "")) == str(size)
                    and all(
                        isinstance(fields.get(k), str) and 0 < len(fields[k]) <= 4096
                        for k in ("fileaeskey", "fileid")
                    )
                ):
                    waiting.set_result(fields)

    async def deliver(self, adapter, event, chat, digest):
        from aiohttp import ClientSession, ClientTimeout, FormData

        if not self.allowed(adapter, event, chat):
            raise ValueError("origin_denied")
        q = adapter.qiwe
        u = https(q.api_url)
        if u.path != "/qiwe/api/qw/doApi" or u.query:
            raise ValueError("provider_endpoint")
        hosts = set(
            filter(
                None,
                os.getenv("QIWE_SENSOR_HISTORY_MEDIA_HOSTS", "").lower().split(","),
            )
        )
        if not hosts:
            raise ValueError("missing_media_hosts")
        if (
            self.recent[event][1] == "direct"
            and not (
                await adapter._ensure_direct_recipient_sendable(chat, guid=q.guid)
            ).success
        ):
            raise ValueError("contact_denied")
        data = upload_image(await trusted_chart(digest))
        md5 = hashlib.md5(data).hexdigest()
        filename = digest + ".jpg"
        # Claim before any external write. Lost receipts, process death or duplicate callbacks
        # cannot repeat an upload/send for this inbound event and image.
        state = Path(
            q.state_dir
            or (Path(os.getenv("HERMES_HOME") or Path.home() / ".hermes") / "state")
        )
        receipts = state / "sensor-history-replies"
        receipts.mkdir(mode=0o700, parents=True, exist_ok=True)
        key = hashlib.sha256(json.dumps([event, chat, digest]).encode()).hexdigest()
        marker = receipts / key
        with marker.open("x") as f:
            f.write("claimed\n")
        async with ClientSession(timeout=ClientTimeout(total=15)) as http:
            upload = FormData()
            upload.add_field("method", "/cloud/cloudUpload")
            upload.add_field("guid", q.guid)
            upload.add_field("file", data, filename=filename, content_type="image/jpeg")
            temp = await post(
                http,
                q.api_url,
                q.token,
                data=upload,
            )
            url = temp["cloudUrl"]
            if https(url).hostname not in hosts:
                raise ValueError("unapproved_media_host")
            async with http.get(url, allow_redirects=False) as resp:
                if await response_bytes(resp, len(data)) != data:
                    raise ValueError("temporary_bytes_changed")
            async with self.registration:
                receipt = await post(
                    http,
                    q.api_url,
                    q.token,
                    json={
                        "method": "/cloud/cdnUploadByUrlAsync",
                        "params": {
                            "guid": q.guid,
                            "filename": filename,
                            "fileUrl": url,
                            "fileType": 1,
                        },
                    },
                )
                rid = receipt["requestId"]
                if not isinstance(rid, str) or not rid.strip() or rid in self.pending:
                    raise ValueError("invalid_correlation")
                future = asyncio.get_running_loop().create_future()
                self.pending[rid] = (future, md5, len(data), filename, q.guid)
            try:
                fields = await asyncio.wait_for(future, 45)
            finally:
                self.pending.pop(rid, None)
            if not self.allowed(adapter, event, chat):
                raise ValueError("callback_or_origin_mismatch")
            if (
                self.recent[event][1] == "direct"
                and not (
                    await adapter._ensure_direct_recipient_sendable(chat, guid=q.guid)
                ).success
            ):
                raise ValueError("contact_denied")
            # Recheck the Profile's history grant after waiting for the CDN callback.
            await trusted_chart(digest)
            body = adapter._build_rich_message_body(
                "image",
                chat,
                dict(
                    fileAesKey=fields["fileaeskey"],
                    fileId=fields["fileid"],
                    fileMd5=fields["filemd5"],
                    fileSize=len(data),
                    filename=filename,
                ),
                guid=q.guid,
            )
            delivered = await post(http, q.api_url, q.token, json=body)
            if (
                type(delivered.get("isSendSuccess")) is not int
                or delivered["isSendSuccess"] != 1
            ):
                raise ValueError("send_unconfirmed")
            marker.write_text("provider_confirmed\n")
