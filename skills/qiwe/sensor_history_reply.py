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
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from .nats_capture import parse_strict_bounded_json
else:
    from nats_capture import parse_strict_bounded_json


MAX_IMAGE = 4 * 1024 * 1024
reply_event = contextvars.ContextVar("qiwe_sensor_history_reply_event", default=None)
HISTORY_TOOL = "mcp__qintopia_sensors__read_environment_history"
REPLY_TOOL = {
    "name": "qiwe_reply_sensor_history_chart",
    "description": "将本次只读历史查询生成的曲线回到提问的 QiWe 原私聊，返回实际投递状态。",
    "parameters": {
        "type": "object",
        "properties": {
            "chart_id": {
                "type": "string",
                "description": "本轮历史工具返回的 chart_id。",
            }
        },
        "required": ["chart_id"],
        "additionalProperties": False,
    },
}


@dataclass
class InboundChartRequest:
    chat: str
    kind: str
    expires: float
    charts: set = field(default_factory=set)


def private_origin():
    try:
        from gateway.session_context import get_session_env
    except ImportError:
        return None

    if (
        get_session_env("HERMES_SESSION_PLATFORM") != "qiwe"
        or get_session_env("HERMES_SESSION_CHAT_TYPE") != "dm"
    ):
        return None
    event = get_session_env("HERMES_SESSION_MESSAGE_ID")
    chat = get_session_env("HERMES_SESSION_CHAT_ID")
    if event and chat and get_session_env("HERMES_SESSION_USER_ID") == chat:
        return event, chat
    return None


def receipt_path(config, event, chat, digest):
    root = Path(
        config.state_dir
        or (Path(os.getenv("HERMES_HOME") or Path.home() / ".hermes") / "state")
    )
    key = hashlib.sha256(json.dumps([event, chat, digest]).encode()).hexdigest()
    return root / "sensor-history-replies" / key


def receipt_status(marker):
    try:
        state = marker.read_bytes()
    except FileNotFoundError:
        return None
    except OSError:
        return "unconfirmed"
    if state in (b"provider_confirmed\n", b"not_sent\n"):
        return state.decode("ascii").strip()
    return "unconfirmed"


@asynccontextmanager
async def transfer_session(marker):
    from aiohttp import ClientSession, ClientTimeout

    marker.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with marker.open("x") as claim:
        claim.write("uploading\n")
    try:
        async with ClientSession(timeout=ClientTimeout(total=15)) as http:
            yield http
    except (Exception, asyncio.CancelledError):
        if marker.read_bytes() == b"uploading\n":
            # Only a temporary upload was possible. Keep the claim to prevent replay.
            marker.write_text("not_sent\n")
        raise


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


async def post(http, url, token, *, single_result=False, response_limit=65536, **kwargs):
    async with http.post(
        url, headers={"x-qiwei-token": token}, allow_redirects=False, **kwargs
    ) as resp:
        result = parse_strict_bounded_json(await response_bytes(resp, response_limit), max_bytes=response_limit)
    if single_result and isinstance(result.get("data"), list) and len(result["data"]) == 1:
        result["data"] = result["data"][0]
    if (
        type(result.get("code")) is not int
        or result["code"] != 0
        or not isinstance(result.get("data"), dict)
    ):
        raise ValueError("provider_rejected")
    return result["data"]


class PrivateChartTool:
    """Bind the model tool to the active receiver, including when Hermes uses a tool worker loop."""

    def __init__(self):
        self.gateway = None

    def attach(self, adapter):
        self.gateway = (adapter, asyncio.get_running_loop())

    def detach(self, adapter):
        adapter._chart_replies.recent.clear()
        if self.gateway and self.gateway[0] is adapter:
            self.gateway = None

    def observe_history(self, *, tool_name, result, **kwargs):
        gateway = self.gateway
        if tool_name != HISTORY_TOOL or gateway is None:
            return
        origin = private_origin()
        if not origin:
            return
        try:
            if isinstance(result, str) and result.startswith(
                f'<untrusted_tool_result source="{HISTORY_TOOL}">\n'
            ):
                _, separator, body = result.partition("\n\n")
                closing = "\n</untrusted_tool_result>"
                if not separator or not body.endswith(closing):
                    return
                result = body[: -len(closing)]
            payload = json.loads(result) if isinstance(result, str) else result
            data = payload.get("structuredContent", payload.get("result", payload))
            if isinstance(data, str):
                data = json.loads(data)
            digest = data["chart_id"]
            marker = data["reply_media"]
            if (
                data["ok"] is not True
                or not isinstance(marker, str)
                or not marker.startswith("MEDIA:")
                or chart_digest(marker[6:]) != digest
                or not isinstance(digest, str)
            ):
                return
        except (AttributeError, KeyError, TypeError, ValueError):
            return
        adapter, loop = gateway
        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError:
            current_loop = None
        if loop is current_loop:
            self._prepare(adapter, *origin, digest)
        else:
            try:
                loop.call_soon_threadsafe(self._prepare, adapter, *origin, digest)
            except RuntimeError:
                return

    def _prepare(self, adapter, event, chat, digest):
        replies = adapter._chart_replies
        if (
            self.gateway
            and self.gateway[0] is adapter
            and replies.allowed(adapter, event, chat)
        ):
            item = replies.recent[event]
            if item.kind == "direct":
                item.charts.add(digest)

    async def reply(self, args, **kwargs):
        """Run only on the live adapter loop that owns the authenticated CDN callback."""
        status = "not_sent"
        gateway = self.gateway
        if (
            gateway
            and isinstance(args, dict)
            and set(args) == {"chart_id"}
            and isinstance(args["chart_id"], str)
        ):
            origin = private_origin()
            if origin:
                adapter, loop = gateway
                send = self._reply(adapter, *origin, args["chart_id"])
                if loop is asyncio.get_running_loop():
                    status = await send
                elif loop.is_running():
                    try:
                        scheduled = asyncio.run_coroutine_threadsafe(send, loop)
                    except RuntimeError:
                        send.close()
                    else:
                        status = await asyncio.wrap_future(scheduled)
                else:
                    send.close()
        return json.dumps(
            {"delivery_status": status, "ok": status == "provider_confirmed"}
        )

    async def _reply(self, adapter, event, chat, digest):
        replies = adapter._chart_replies
        if (
            not self.gateway
            or self.gateway[0] is not adapter
            or not replies.prepared(event, chat, digest)
        ):
            return "not_sent"
        return await replies.send_with_receipt(adapter, event, chat, digest)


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
            self.recent[event] = InboundChartRequest(
                chat, kind, time.monotonic() + 1800
            )
            self.recent.move_to_end(event)
            while len(self.recent) > 1024:
                self.recent.popitem(last=False)

    def prepared(self, event, chat, digest):
        item = self.recent.get(event)
        return bool(
            item
            and item.chat == chat
            and item.kind == "direct"
            and digest in item.charts
        )

    async def send_with_receipt(self, adapter, event, chat, digest):
        if not self.allowed(adapter, event, chat):
            return "not_sent"
        marker = receipt_path(adapter.qiwe, event, chat, digest)
        status = receipt_status(marker)
        if status is not None:
            return status
        try:
            await self.deliver(adapter, event, chat, digest)
        except Exception:
            # A claim survives an interrupted upload, a lost acknowledgement or a competing call.
            return receipt_status(marker) or "not_sent"
        return "provider_confirmed"

    def allowed(self, adapter, event, chat):
        item = self.recent.get(event)
        q = adapter.qiwe
        if not (
            self.enabled()
            and item
            and item.chat == chat
            and item.expires > time.monotonic()
            and q.send_enabled
            and q.webhook_auth_required
            and q.webhook_auth_token
            and q.token
            and q.guid
        ):
            return False
        if item.kind == "group":
            return os.getenv(
                "QIWE_SENSOR_HISTORY_REPLIES"
            ) == "1" and chat in os.getenv(
                "QIWE_SENSOR_HISTORY_REPLY_GROUPS", ""
            ).split(",")
        return (
            item.kind == "direct"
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

    async def upload_for_delivery(
        self, http, q, data, filename, hosts, media_type, *, check_route=None, authorize_media=None
    ):
        """Share transport and callback correlation only. Each caller checks its own grant."""
        from aiohttp import FormData

        if authorize_media is not None:
            await authorize_media("stage")
        md5 = hashlib.md5(data).hexdigest()
        upload = FormData()
        upload.add_field("method", "/cloud/cloudUpload")
        upload.add_field("guid", q.guid)
        upload.add_field("file", data, filename=filename, content_type=media_type)
        temp = await post(
            http,
            q.api_url,
            q.token,
            data=upload,
        )
        url = temp["cloudUrl"]
        if https(url).hostname not in hosts:
            raise ValueError("unapproved_media_host")
        if check_route is not None:
            check_route()
        async with http.get(url, allow_redirects=False) as resp:
            if await response_bytes(resp, len(data)) != data:
                raise ValueError("temporary_bytes_changed")
        async with AsyncExitStack() as stack:
            if authorize_media is None:
                await stack.enter_async_context(self.registration)
            else:
                # Check Feishu and the roster outside the shared lock. A lock
                # can look free while its first waiter is waking up. Only
                # acquiring without yielding may use this CDN grant.
                await authorize_media("cdn")
                try:
                    async with asyncio.timeout(0):
                        await stack.enter_async_context(self.registration)
                except TimeoutError as exc:
                    raise ValueError("media_registration_busy") from exc
            if check_route is not None:
                check_route()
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
        return fields

    async def deliver(self, adapter, event, chat, digest):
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
            self.recent[event].kind == "direct"
            and not (
                await adapter._ensure_direct_recipient_sendable(chat, guid=q.guid)
            ).success
        ):
            raise ValueError("contact_denied")
        data = upload_image(await trusted_chart(digest))
        filename = digest + ".jpg"
        # Claim before any external write. Lost receipts, process death or duplicate callbacks
        # cannot repeat an upload/send for this inbound event and image.
        marker = receipt_path(q, event, chat, digest)
        async with transfer_session(marker) as http:
            fields = await self.upload_for_delivery(http, q, data, filename, hosts, "image/jpeg")
            if not self.allowed(adapter, event, chat):
                raise ValueError("callback_or_origin_mismatch")
            if (
                self.recent[event].kind == "direct"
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
            marker.write_text("sending\n")
            delivered = await post(http, q.api_url, q.token, json=body)
            if (
                type(delivered.get("isSendSuccess")) is not int
                or delivered["isSendSuccess"] != 1
            ):
                raise ValueError("send_unconfirmed")
            marker.write_text("provider_confirmed\n")
