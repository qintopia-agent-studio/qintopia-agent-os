"""Exercise the actual HTTP client on loopback, separate from the simulated parser boundary."""

import asyncio
import json
import unittest

import adapter as adapter_module
from adapter import QiWeAdapter


class TextTransportTests(unittest.TestCase):
    @unittest.skipUnless(adapter_module.AIOHTTP_AVAILABLE, "requires aiohttp for loopback transport")
    def test_text_client_does_not_replay_redirects(self):
        async def run():
            from aiohttp import web

            calls = []
            status = 307

            async def receive(request):
                self.assertEqual(request.headers.get("Accept-Encoding"), "identity")
                calls.append((request.path, (await request.json())["method"]))
                if status == 503:
                    # A known HTTP failure must not wait for the end of a chunked body.
                    wait_for_client = release
                    response = web.StreamResponse(status=503)
                    await response.prepare(request)
                    await wait_for_client.wait()
                    return response
                if status == 200:
                    import gzip
                    receipt = json.dumps({"code": 0, "data": {"isSendSuccess": 1}}).encode()
                    return web.Response(body=gzip.compress(receipt), headers={"Content-Encoding": "gzip"})
                return web.json_response(
                    {"code": 0, "data": {"isSendSuccess": 1, "msgServerId": 7}},
                    headers={"Location": "/other"}, status=status if request.path == "/original" else 200,
                )

            app = web.Application()
            app.router.add_post("/original", receive)
            app.router.add_post("/other", receive)
            runner = web.AppRunner(app)
            await runner.setup()
            try:
                site = web.TCPSite(runner, "127.0.0.1", 0)
                await site.start()
                url = f"http://127.0.0.1:{runner.addresses[0][1]}/original"
                adapter = QiWeAdapter(type("Config", (), {"extra": {}})())
                adapter.qiwe.api_url, adapter.qiwe.token, adapter.qiwe.send_enabled = url, "simulated", True
                for group in (True, False):
                    body = adapter._build_send_body("42", "早安", guid="g", is_group=group)
                    calls.clear()
                    adapter.qiwe.token = "bad\nheader"
                    blocked = await adapter._post_qiwe_body(body)
                    self.assertEqual(blocked.raw_response, {"outcome": "not_submitted"})
                    self.assertFalse(blocked.retryable)
                    self.assertEqual(calls, [])
                    adapter.qiwe.token = "simulated"
                    for status in (307, 308, 503, 200, 201):
                        calls.clear()
                        release = asyncio.Event()
                        try:
                            result = await asyncio.wait_for(adapter._post_qiwe_body(body), timeout=3)
                        finally:
                            release.set()
                        self.assertEqual(calls, [("/original", body["method"])])
                        self.assertIs(result.retryable, False)
                        if status == 201:
                            self.assertTrue(result.success)
                            self.assertEqual(result.raw_response["data"]["msgServerId"], "7")
                        else:
                            self.assertFalse(result.success)
                            self.assertEqual(result.raw_response, {"outcome": "unknown"})
            finally:
                await runner.cleanup()

        asyncio.run(run())

    @unittest.skipUnless(adapter_module.AIOHTTP_AVAILABLE, "requires aiohttp for loopback transport")
    def test_text_connection_failure_precedes_submission(self):
        import socket

        adapter = QiWeAdapter(type("Config", (), {"extra": {}})())
        adapter.qiwe.token, adapter.qiwe.send_enabled = "simulated", True
        with socket.socket() as closed:
            closed.bind(("127.0.0.1", 0))  # Bound but deliberately not listening.
            adapter.qiwe.api_url = f"http://127.0.0.1:{closed.getsockname()[1]}/refused"
            for group in (True, False):
                result = asyncio.run(adapter._post_qiwe_body(
                    adapter._build_send_body("42", "通知", guid="g", is_group=group)))
                self.assertFalse(result.success)
                self.assertFalse(result.retryable)
                self.assertEqual(result.raw_response, {"outcome": "not_submitted"})
