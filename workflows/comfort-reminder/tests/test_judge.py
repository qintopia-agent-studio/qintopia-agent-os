import json
import os
import sys
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import judge


def answer(draft):
    return {"choice": "值得招呼", "reason": "本批有新读数。", "draft": draft}


class Validation(unittest.TestCase):
    def test_joint_measurements_are_local_and_each_location_is_required(self):
        ctx = {"candidates": {
            judge.FIREPLACE: {"kind": "first", "temperature": 20.1},
            judge.SUNROOM: {"kind": "repeat", "temperature": 24},
        }}
        good = "三楼晴窗山房窗边24℃，一楼壁炉区20.1℃，书想去哪儿？"
        self.assertEqual(judge.validate_comparison(ctx, {"draft": good})["draft"], good)
        for bad in (
            "一楼大厅20.1℃，三楼晴窗山房窗边24℃。",
            "一楼壁炉区20.1℃，二楼书房，三楼晴窗山房窗边24℃。",
            "一楼壁炉区20.1℃，三楼晴窗山房窗边有书门口24℃。",
            good + "大家都围坐在这里了。",
            good + "大家都围着喝茶呢。",
            good + "窗外正下着大雪。",
            "一楼壁炉区20.1℃，来翻书？",
            "一楼壁炉区24℃，三楼晴窗山房窗边20.1℃。",
            "一楼壁炉区窗边20.1℃，三楼晴窗山房24℃。",
            "一楼壁炉区20.1℃，三楼晴窗山房窗边24℃，太阳正好。",
            "一楼壁炉区20.1℃，三楼晴窗山房窗边24℃，火烧得正旺。",
            "一楼壁炉区20.1℃，三楼晴窗山房窗边24℃，湿度50%。",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                judge.validate_comparison(ctx, {"draft": bad})
        with self.assertRaises(ValueError):
            judge.validate_comparison({**ctx, "drafts": [{"draft": good}]}, {"draft": good})

    def test_unitless_temperature_is_distinct_from_floor_time_and_counts(self):
        room = {"temperature": 20.6, "area": "三楼晴窗山房"}
        for text in (
            "温度刚好是20.6，来坐坐呀。",
            "的温度计刚刚报了二十点六，可以坐坐。",
            "现在只有二十，窗边暖起来了。",
            "这会儿是２０．６，暖起来了。",
        ):
            with (
                self.subTest(text=text),
                self.assertRaisesRegex(ValueError, "温度数值"),
            ):
                judge.validate(room, answer("三楼晴窗山房" + text))
        for text in (
            "的温度下午三点还挺合适。",
            "比一楼暖，下午三点半有空呀。",
            "的温度不错，这会儿只有两个人。",
            "这会儿不到十二个人。",
            "比一楼亮，三点一刻来坐坐呀。",
        ):
            draft = "三楼晴窗山房" + text
            with self.subTest(draft=draft):
                self.assertEqual(judge.validate(room, answer(draft))["draft"], draft)
        hot = {**room, "temperature": 32.8}
        with self.assertRaisesRegex(ValueError, "整屋"):
            judge.validate(hot, answer("三楼晴窗山房人在屋里的体感现在是32.8度。"))
        valid = "三楼晴窗山房的探头读到32.8℃，人在屋里觉得挺舒服。"
        self.assertEqual(judge.validate(hot, answer(valid))["draft"], valid)

    def test_copy_threshold_alias_and_quiet_decisions(self):
        room = {"temperature": 21.9, "area": "三楼晴窗山房"}
        draft = judge.validate(room, answer("3楼活动区开始暖起来了。"))
        self.assertEqual(draft["draft"], "三楼晴窗山房开始暖起来了。")
        for t in (
            "二十一点九度",
            "华氏七十一",
            "２１．９℃",
            "70°F",
            "室温接近二十",
            "温度才21",
            "不到二十摄氏度",
        ):
            with self.subTest(t=t), self.assertRaises(ValueError):
                judge.validate(room, answer("三楼晴窗山房" + t + "。"))
        self.assertEqual(
            judge.validate(
                {**room, "temperature": 22}, answer("三楼晴窗山房刚到22℃。")
            )["choice"],
            "值得招呼",
        )
        for invalid in (
            {**draft, "choice": "略过"},
            {**draft, "token": "unexpected"},
            {**draft, "reason": " "},
            {**draft, "draft": "楼上挺暖的。"},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                judge.validate(room, invalid)


class ModelProtocol(unittest.TestCase):
    def setUp(self):
        voice = patch.object(judge, "profile_voice", return_value="模拟二花说话风格")
        voice.start()
        self.addCleanup(voice.stop)
        testcase = self
        self.requests = []
        self.response_status = 200
        self.response_text = json.dumps(
            {"draft": "三楼活动区窗边暖起来了。"},
            ensure_ascii=False,
        )

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                testcase.requests.append(
                    (self.path, self.headers["Authorization"], json.loads(body))
                )
                self.send_response(testcase.response_status)
                if testcase.response_status == 307:
                    self.send_header("Location", "/redirect-target")
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {
                            "choices": [
                                {"message": {"content": testcase.response_text}}
                            ],
                        }
                    ).encode()
                )

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        ).start()
        self.addCleanup(server.shutdown)
        env = patch.dict(
            os.environ,
            {
                "QINTOPIA_PROFILE_ID": "erhua",
                "QINTOPIA_LLM_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
                "QINTOPIA_LLM_API_KEY": "local-simulation-only",
                "QINTOPIA_LLM_MODEL": "simulated-erhua",
            },
            clear=True,
        )
        env.start()
        self.addCleanup(env.stop)
        self.candidate = {
            "area": "三楼晴窗山房",
            "tick": 1000,
            "kind": "sun",
            "temperature": 20.6,
            "private_id": "omitted",
        }

    def decide(self, notes):
        areas = {
            area: {
                "coverage": "complete",
                "temperature": {},
                "humidity": {},
                "device_id": "private",
            }
            for area in ("一楼壁炉区", "三楼晴窗山房")
        }
        context = {
            "tick": 1000,
            "areas": areas,
            "candidates": {"三楼晴窗山房": self.candidate},
            "feedback": [],
            "drafts": [],
            "last_mentioned": None,
            **notes,
        }
        return judge.validate_comparison(context, judge.judge_comparison(context))

    def feedback(self, tick=900, **changes):
        return {
            "area": "三楼晴窗山房",
            "tick": tick,
            "recorded_at": tick,
            "kind": "candidate",
            "fact": "确认",
            "timing": "正好",
            "note": "有太阳",
            **changes,
        }

    def test_text_only_request_limits_context_to_prior_evidence(self):
        context = {
            "feedback": [
                self.feedback(),
                self.feedback(recorded_at=1001),
                self.feedback(area="一楼壁炉区"),
                self.feedback(tick=1001),
                self.feedback(fact="未知", timing="未知"),
            ],
            "drafts": [
                {"tick": 1, "area": "三楼晴窗山房", "draft": "早先暖过。"},
                {"tick": 2, "area": "一楼壁炉区", "draft": "别处。"},
                {"tick": 1000, "area": "一楼壁炉区", "draft": "同批已拟过。"},
                {"tick": 1000, "area": "三楼晴窗山房", "draft": "未判定。"},
                {"tick": 1001, "area": "一楼壁炉区", "draft": "未来。"},
            ],
        }
        self.assertEqual(self.decide(context)["draft"], "三楼晴窗山房窗边暖起来了。")
        ((path, auth, body),) = self.requests
        self.assertEqual(
            (path, auth, body["model"]),
            ("/v1/chat/completions", "Bearer local-simulation-only", "simulated-erhua"),
        )
        self.assertNotIn("tools", body)
        inputs = json.loads(body["messages"][1]["content"])
        self.assertEqual(
            [f["area"] for f in inputs["feedback"]], ["三楼晴窗山房", "一楼壁炉区"]
        )
        self.assertEqual(
            [d["draft"] for d in inputs["drafts"]], ["早先暖过。", "别处。"]
        )
        self.assertEqual(inputs["last_mentioned"], inputs["drafts"][-1])
        self.assertEqual(set(inputs["areas"]), {"一楼壁炉区", "三楼晴窗山房"})
        self.assertNotIn("device_id", inputs["areas"]["一楼壁炉区"])
        self.assertNotIn("private_id", inputs["candidates"]["三楼晴窗山房"])
        self.assertIsNone(inputs["candidates"]["三楼晴窗山房"]["draft_temperature"])

    def test_model_requires_the_window_temperature_at_its_inclusive_lower_limit(self):
        self.candidate["temperature"] = 24
        draft = "三楼晴窗山房窗边都有24度了，我倒想去翻会儿书。"
        self.response_text = json.dumps(
            {**answer(draft), "area": "三楼晴窗山房"}, ensure_ascii=False
        )
        self.assertEqual(self.decide({})["draft"], draft)
        payload = json.loads(self.requests[0][2]["messages"][1]["content"])
        self.assertTrue(payload["candidates"]["三楼晴窗山房"]["temperature_required"])
        self.assertEqual(payload["candidates"]["三楼晴窗山房"]["draft_temperature"], 24)

    def test_model_receives_exact_joint_due_and_measurements(self):
        draft = "一楼壁炉区23℃，三楼晴窗山房窗边25℃，去哪儿看书好呢？"
        self.response_text = json.dumps({"draft": draft})
        due = {judge.FIREPLACE: "first", judge.SUNROOM: "repeat"}
        candidates = {
            area: {"area": area, "kind": due[area], "temperature": temp}
            for area, temp in ((judge.FIREPLACE, 23), (judge.SUNROOM, 25))
        }
        self.assertEqual(self.decide({"candidates": candidates, "due": due})["draft"], draft)
        payload = json.loads(self.requests[0][2]["messages"][1]["content"])
        self.assertEqual(payload["due"], due)
        for area, candidate in candidates.items():
            self.assertTrue(payload["candidates"][area]["temperature_required"])
            self.assertEqual(payload["candidates"][area]["draft_temperature"], candidate["temperature"])

    def test_uncertain_cause_and_invalid_response(self):
        self.response_text = json.dumps(
            dict(answer("三楼晴窗山房这会儿的阳光正好。"), area="三楼晴窗山房"),
            ensure_ascii=False,
        )
        with self.assertRaisesRegex(ValueError, "原因"):
            self.decide({"feedback": [self.feedback()]})
        with self.assertRaisesRegex(ValueError, "原因"):
            self.decide({"feedback": [self.feedback(tick=1000)]})
        for invalid in (
            '{"choice":"略过","reason":"a","draft":"","draft":"b"}',
            "I chose to say hello.",
            '["略过", "安静", ""]',
        ):
            self.response_text = invalid
            with self.assertRaises(ValueError):
                self.decide({})

    def test_model_failure_leaves_no_substitute_decision_or_redirect(self):
        with (
            patch.dict(os.environ, {"QINTOPIA_PROFILE_ID": "silaoshi"}),
            self.assertRaises(PermissionError),
        ):
            self.decide({})
        with (
            patch.dict(
                os.environ,
                {"QINTOPIA_ERHUA_COMFORT_LLM_BASE_URL": "http://example.invalid/v1"},
            ),
            self.assertRaisesRegex(ValueError, "HTTPS"),
        ):
            self.decide({})
        self.assertEqual(self.requests, [])
        self.response_status = 307
        with self.assertRaisesRegex(RuntimeError, "307"):
            self.decide({})
        self.assertEqual(len(self.requests), 1)
        with (
            patch("judge.http.client.HTTPConnection.connect", side_effect=TimeoutError),
            self.assertRaisesRegex(RuntimeError, "未得到判断"),
        ):
            self.decide({})


if __name__ == "__main__":
    unittest.main()
