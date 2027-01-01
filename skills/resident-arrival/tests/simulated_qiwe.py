"""Simulated provider outside the real local socket and QiWe transport."""
import asyncio
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import types
from unittest.mock import MagicMock, patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / "qiwe"))
import adapter as qiwe
import arrival_service as service

spec = importlib.util.spec_from_file_location("arrival_test_plugin", ROOT / "__init__.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+BhcAAAAAASUVORK5CYII=")


class Response:
    def __init__(self, data):
        self.data = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.status, self.content = 200, self
        self.content_length = len(self.data)
        self.headers = MagicMock()
        self.headers.getall.return_value = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        pass

    def raise_for_status(self):
        pass

    async def iter_chunked(self, limit):
        yield self.data


class SimulatedQiWe:
    async def start(self, stack, root, targets):
        self.root = root
        self.targets = targets
        self.path = str(root / "out.sock")
        self.file = root / "gateway.json"
        self.rooms = None
        self.queries = []
        self.uid = os.geteuid() + 1
        self.config = {"enabled": True, "socket": self.path, "service_uid": self.uid, "guid": "simulated-device",
                       "media_hosts": ["media.example.test"], "targets": self.targets}
        self.save()
        stack.enter_context(patch.dict(os.environ, {"HERMES_HOME": str(Path.home() / ".hermes/profiles/erhua")}))
        self.peer = stack.enter_context(patch.object(plugin.access, "peer_uid", return_value=self.uid))
        stack.enter_context(patch.object(service, "peer_uid", return_value=self.uid + 1))
        self.adapter = object.__new__(qiwe.QiWeAdapter)
        self.adapter.qiwe = qiwe.QiWeConfig(token="simulated", guid="simulated-device",
            api_url="https://provider.example.test/qiwe/api/qw/doApi", webhook_auth_required=True,
            webhook_auth_token="simulated-auth")
        self.adapter._chart_replies = qiwe.ChartReplies()
        self.sender = service.QiWeSender({"socket": self.path, "server_uid": self.uid + 1, "targets": self.targets})
        self.gateway = await plugin.ArrivalGateway.connect(self.adapter, self.file)
        self.image = self.root / "original.png"
        self.image.write_bytes(PNG)
        self.calls, self.uploads = [], []
        self.receipt = {"isSendSuccess": 1, "msgUniqueIdentifier": "simulated-message"}
        self.after_stage = lambda: None
        self.after_upload = lambda: None
        outer = self

        class Upload:
            def add_field(self, field, value, **kwargs):
                if field == "file":
                    outer.uploads.append((value, kwargs))

        http = MagicMock()
        http.__aenter__.return_value = http
        http.post.side_effect = self.post
        http.get.return_value = Response(PNG)
        stack.enter_context(patch.object(qiwe, "ClientSession", return_value=http))
        stack.enter_context(patch.object(qiwe, "ClientTimeout", MagicMock()))
        stack.enter_context(patch.dict(sys.modules, {"aiohttp": types.SimpleNamespace(FormData=Upload)}))

    def save(self):
        self.file.write_text(json.dumps(self.config))
        self.file.chmod(0o600)

    def post(self, url, **kwargs):
        assert url == self.adapter.qiwe.api_url
        assert not kwargs["allow_redirects"]
        if isinstance(kwargs.get("data"), bytes):
            assert kwargs["headers"]["Accept-Encoding"] == "identity"
            kwargs["json"] = json.loads(kwargs.pop("data"))
        elif "data" in kwargs:
            self.after_stage()
            return Response({"code": 0, "data": {"cloudUrl": "https://media.example.test/card.png"}})
        body = kwargs["json"]
        if body["method"] == "/room/batchGetRoomDetail":
            if set(kwargs) != {"json", "headers", "allow_redirects"}:
                raise TypeError("unexpected_room_query_option")
            chat, = body["params"]["roomIdList"]
            assert body["params"]["guid"] == "simulated-device"
            assert chat in {value["conversation_ref"] for value in self.targets.values()}
            self.queries.append(chat)
            rooms = self.rooms if self.rooms is not None else [
                {"roomId": chat, "memberList": [{"userId": "synthetic-resident"}]}]
            return Response({"code": 0, "data": {"roomList": rooms}})
        if body["method"] == "/cloud/cdnUploadByUrlAsync":
            request_id = str(uuid4())
            fields = {"fileAesKey": "simulated-key", "fileId": "simulated-file", "fileMd5": hashlib.md5(PNG).hexdigest(),
                      "fileSize": len(PNG), "filename": body["params"]["filename"]}
            row = dict(requestId=request_id, cmd=20000, guid="simulated-device", msgData=fields)
            receiver = self.adapter._chart_replies
            asyncio.create_task(receiver.callback({"data": [dict(row, guid="wrong"), row, row]}))
            self.after_upload()
            return Response({"code": 0, "data": {"requestId": request_id}})
        self.calls.append(body)
        if isinstance(self.receipt, bytes):
            return Response(self.receipt)
        return Response({"code": 0, "data": [self.receipt] if body["method"] == "/msg/sendHyperText" else self.receipt})
