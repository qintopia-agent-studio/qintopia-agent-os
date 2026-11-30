import os
import base64
import hashlib
import json
import tempfile
import sys
import unittest
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sensors
from service import Reader
from acceptance_export import SOURCE, reconcile
from collect_history import report_pages, run_cycle
from history_query import largest_rise, metric, read_history
from history_store import MINUTE, cover, day_bounds, lock_device, write_rows


class PageContract(unittest.TestCase):
    def test_camel_snake_short_pages_and_half_open_end(self):
        paths = []

        def get(path):
            q = parse_qs(urlsplit(path).query)
            paths.append(q)
            if len(paths) == 1:
                return {
                    "result": {
                        "hasMore": True,
                        "lastRowKey": "a+/=",
                        "total": 1000,
                        "logs": [],
                    }
                }
            return {
                "result": {
                    "has_more": False,
                    "logs": [
                        {"event_time": 29, "code": "humidity_value", "value": "45"}
                    ],
                }
            }

        self.assertEqual(
            list(report_pages(get, "fixture", {"humidity_value"}, 10, 30)),
            [(29, "humidity_value", "45")],
        )
        self.assertEqual(paths[1]["last_row_key"], ["a+/="])
        self.assertEqual(paths[1]["end_time"], ["29"])

    def test_incomplete_pages_and_out_of_window_fail_closed(self):
        for result in (
            {"logs": []},
            {"hasMore": False, "total": 2},
            {"hasMore": False, "logs": None},
            {"hasMore": 0},
            {"has_more": True, "logs": []},
            {"hasMore": True, "lastRowKey": "repeat", "logs": []},
            {
                "hasMore": False,
                "logs": [{"eventTime": 20, "code": "temp_current", "value": 1}],
            },
        ):
            with self.subTest(result=result), self.assertRaises(ValueError):
                list(
                    report_pages(
                        lambda _: {"result": result},
                        "fixture",
                        {"temp_current"},
                        10,
                        20,
                    )
                )

    def test_empty_terminal_marker_after_a_cursor_is_incomplete(self):
        pages = iter(
            [
                {"hasMore": True, "lastRowKey": "next", "logs": []},
                {"hasMore": False},
            ]
        )
        with self.assertRaisesRegex(ValueError, "invalid_page"):
            list(
                report_pages(
                    lambda _: {"result": next(pages)}, "fixture", {"temp_current"}, 10, 20
                )
            )

    def test_yesterday_and_rise_never_bridge_unknown_coverage(self):
        now = datetime.fromisoformat("2026-11-28T16:01:00+00:00")
        self.assertEqual(day_bounds("昨天", now)[0], "2026-11-28")
        start = 1000000
        rows = [(start, 10), (start + MINUTE, 11), (start + 2 * MINUTE, 30)]
        coverage = [
            (start, start + MINUTE + 1, "complete"),
            (start + MINUTE + 1, start + 2 * MINUTE, "pending"),
            (start + 2 * MINUTE, start + 3 * MINUTE, "complete"),
        ]
        summary, runs, gaps = metric(rows, coverage, start, start + 3 * MINUTE, None)
        self.assertEqual(largest_rise(runs)["delta_C"], 1)
        self.assertEqual([g[2] for g in gaps], ["pending"])


TEST_DSN = os.getenv("SENSOR_HISTORY_TEST_DSN") or (
    os.getenv("QINTOPIA_TEST_RUN_DIR") and os.getenv("QINTOPIA_SIDECAR_DATABASE_URL")
)


@unittest.skipUnless(TEST_DSN, "requires isolated migrated PostgreSQL")
class HistoryDatabase(unittest.TestCase):
    def setUp(self):
        import psycopg

        chart_font = Path(__file__).with_name("fixtures") / "chart-test.otf"
        font_config = patch.dict(os.environ, {"SENSOR_HISTORY_FONT": str(chart_font)})
        font_config.start()
        self.addCleanup(font_config.stop)

        self.db = lambda: psycopg.connect(
            TEST_DSN,
            autocommit=True,
            options="-c search_path=qintopia_environment,pg_catalog",
        )
        self.prefix = uuid.uuid4().hex
        self.devices = [
            dict(name=a, area=a, device_id=self.prefix + a, profile="test")
            for a in ("A", "B")
        ]
        for d in self.devices:
            d["area"] += self.prefix
        self.model = {
            "test": {
                "temp_current": {
                    "scale": 1,
                    "unit_from": {"code": "scale_mode", "values": {"c": "℃"}},
                },
                "humidity_value": {"scale": 1, "unit": "%"},
            }
        }
        _, self.start, self.end = day_bounds("2026-11-28")
        self.now = self.start + 60 * MINUTE
        self.logs = []
        self.addCleanup(self.cleanup)

    def cleanup(self):
        ids = [d["device_id"] for d in self.devices]
        with self.db() as db:
            for tab in (
                "conflicts",
                "observations",
                "unit_reports",
                "coverage",
                "progress",
                "sync_failures",
            ):
                db.execute("DELETE FROM " + tab + " WHERE device_id=ANY(%s)", (ids,))

    def tick(self, get, now=None):
        return run_cycle(
            get,
            self.devices,
            self.model,
            now=now or self.now,
            retention=60 * MINUTE,
            overlap=10 * MINUTE,
            window=60 * MINUTE,
            database=self.db,
            log=self.logs.append,
        )

    def test_empty_first_page_advances_only_coverage_and_progress(self):
        first, second = self.devices

        def empty_page(path):
            key = "hasMore" if first["device_id"] in path else "has_more"
            return {"result": {key: False}}

        self.assertTrue(self.tick(empty_page))
        with self.db() as db:
            for device in (first, second):
                params = (device["device_id"],)
                coverage = db.execute(
                    "SELECT start_ms,end_ms,source FROM coverage WHERE device_id=%s", params
                ).fetchall()
                progress = db.execute(
                    "SELECT next_ms FROM progress WHERE device_id=%s", params
                ).fetchone()
                observations = db.execute(
                    "SELECT count(*) FROM observations WHERE device_id=%s", params
                ).fetchone()
                self.assertEqual(coverage, [(self.now - 60 * MINUTE, self.now, "cloud")])
                self.assertEqual(progress, (self.now,))
                self.assertEqual(observations, (0,))

    def test_failed_window_other_area_restart_late_conflict_lock_and_expiry(self):
        a, b = self.devices
        t = self.now - 4 * MINUTE

        def page(path):
            if a["device_id"] in path:
                if "last_row_key=again" in path:
                    raise sensors.QueryError("涂鸦 HTTP 503。")
                return {
                    "result": {
                        "hasMore": True,
                        "lastRowKey": "again",
                        "logs": [
                            {"code": "humidity_value", "value": "420", "eventTime": t}
                        ],
                    }
                }
            return {"result": {"has_more": False, "logs": []}}

        self.assertFalse(self.tick(page))
        affected = read_history(
            [a["area"], b["area"]],
            "2026-11-28",
            self.devices,
            self.model,
            database=self.db,
        )["devices"]
        self.assertEqual(affected[0]["failed_window"]["error"], "tuya_503")
        self.assertNotIn("failed_window", affected[1])
        with self.db() as db:
            self.assertEqual(
                db.execute(
                    "SELECT device_id,next_ms FROM progress WHERE device_id=ANY(%s)",
                    ([a["device_id"], b["device_id"]],),
                ).fetchall(),
                [(b["device_id"], self.now)],
            )
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM observations WHERE device_id=%s",
                    (a["device_id"],),
                ).fetchone()[0],
                0,
            )
        events = [
            (t - 2, "temp_current", 250),
            (t - 1, "scale_mode", "c"),
            (t, "temp_current", 210),
            (t, "humidity_value", 420),
            (t + 1, "humidity_value", 420),
        ]

        def healthy(path):
            rows = events if a["device_id"] in path else []
            return {
                "result": {
                    "hasMore": False,
                    "logs": [dict(eventTime=ms, code=c, value=v) for ms, c, v in rows],
                }
            }

        self.assertTrue(self.tick(healthy))
        events.extend([(t + 2, "humidity_value", 425), (t, "temp_current", 240)])
        self.assertTrue(self.tick(healthy))
        self.assertTrue(self.tick(healthy))
        with self.db() as db:
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM observations WHERE device_id=%s",
                    (a["device_id"],),
                ).fetchone()[0],
                5,
            )
            self.assertEqual(
                db.execute(
                    "SELECT existing_raw,incoming_raw FROM conflicts WHERE device_id=%s",
                    (a["device_id"],),
                ).fetchall(),
                [(210, 240)],
            )
            self.assertTrue(lock_device(db, a["device_id"]))
            self.assertTrue(
                self.tick(
                    lambda _: {"result": {"hasMore": False, "logs": []}},
                    self.now + MINUTE,
                )
            )
        self.assertTrue(any(r["status"] == "busy" for r in self.logs))
        self.assertTrue(
            self.tick(
                lambda _: {"result": {"hasMore": False, "logs": []}},
                self.now + 3 * 60 * MINUTE,
            )
        )
        result = read_history(
            [a["area"], b["area"]],
            "2026-11-28",
            self.devices,
            self.model,
            at="05:00",
            database=self.db,
        )
        x, y = result["devices"]
        self.assertEqual(x["metrics"]["temp_current"]["unit_unconfirmed"], 1)
        self.assertEqual(x["metrics"]["temp_current"]["range"], [21, 21])
        self.assertEqual(y["metrics"]["humidity_value"]["count"], 0)
        states = {s["status"] for s in x["coverage"]}
        self.assertEqual(states, {"complete", "expired", "pending"})
        self.assertEqual(
            x["metrics"]["temp_current"]["at_minute"]["coverage"], "pending"
        )

    def test_sunroom_aliases_share_the_registered_readings_and_chart_title(self):
        from PIL import ImageDraw
        from history_chart import font

        device = self.devices[1]
        device["area"] = "3楼活动区"
        did = device["device_id"]
        with self.db() as db:
            cover(db, did, device["area"], self.start, self.end, "cloud")
            write_rows(
                db,
                [
                    (
                        did,
                        "temp_current",
                        self.start + MINUTE,
                        device["area"],
                        217,
                        21.7,
                        "℃",
                    )
                ],
                "cloud",
            )
        with patch.object(
            ImageDraw.ImageDraw,
            "text",
            autospec=True,
            side_effect=ImageDraw.ImageDraw.text,
        ) as draw:
            result = read_history(
                ["三楼晴窗山房", "晴窗", "3楼活动区"],
                "2026-11-28",
                self.devices,
                self.model,
                at="05:30",
                database=self.db,
            )
        (item,) = [row for row in result["devices"] if row["device"] == device["name"]]
        self.assertEqual(
            (item["area"], item["display_area"]), ("3楼活动区", "三楼晴窗山房")
        )
        temp = item["metrics"]["temp_current"]
        self.assertEqual(
            (temp["count"], temp["range"], temp["at_minute"]["reports"]),
            (1, [21.7, 21.7], 0),
        )
        self.assertIn("no_report", [gap["status"] for gap in temp["gaps"]])
        titles = [call.args[2] for call in draw.call_args_list if call.args[1][0] == 42]
        self.assertTrue(any(title.startswith("三楼晴窗山房") for title in titles))
        self.assertFalse(any("活动区" in title for title in titles))
        face = font(24)
        missing = bytes(face.getmask("\uffff"))
        self.assertTrue(
            all(bytes(face.getmask(c)) != missing for c in item["display_area"])
        )

    def test_midnight_relocation_and_old_area_survives_rename(self):
        device = self.devices[0]
        old = "旧区域" + self.prefix
        device["history_areas"] = [
            dict(from_ms=0, area=old),
            dict(from_ms=self.start, area=device["area"]),
        ]

        def cloud(path):
            vals = parse_qs(urlsplit(path).query)
            lo, hi = int(vals["start_time"][0]), int(vals["end_time"][0])
            return {
                "result": {
                    "hasMore": False,
                    "logs": [
                        dict(code="humidity_value", value=400, eventTime=ms)
                        for ms in (self.start - 1, self.start, self.start + 1)
                        if lo <= ms <= hi
                    ],
                }
            }

        self.assertTrue(self.tick(cloud, self.start + MINUTE))
        before = read_history([old], "2026-11-27", [], {}, database=self.db)["devices"][
            0
        ]
        after = read_history(
            [device["area"]], "2026-11-28", self.devices, self.model, database=self.db
        )["devices"][0]
        self.assertEqual(before["metrics"]["humidity_value"]["count"], 1)
        self.assertEqual(after["metrics"]["humidity_value"]["count"], 2)
        self.assertEqual(after["metrics"]["temp_current"]["count"], 0)

    def test_single_profile_history_revocation_does_not_stop_other_tools_or_collection(
        self,
    ):
        with tempfile.TemporaryDirectory() as tmp:
            grants = Path(tmp) / "grants.json"
            first, second = uuid.uuid4().hex * 2, uuid.uuid4().hex * 2
            bindings = {
                name: hashlib.sha256(token.encode()).hexdigest()
                for name, token in (("erhua", first), ("silaoshi", second))
            }

            def save(allowed):
                pending = grants.with_suffix(".new")
                pending.write_text(json.dumps(allowed))
                pending.replace(grants)

            save(bindings)
            service = Reader()
            op = dict(op="history", areas=[self.devices[0]["area"]], date="2026-11-28")

            def query(token):
                return service.handle(dict(op, history_token=token))

            with (
                patch.dict(
                    os.environ,
                    {
                        "QINTOPIA_SENSOR_HISTORY_GRANTS_FILE": str(grants),
                        "SENSOR_HISTORY_DSN": TEST_DSN,
                    },
                ),
                patch.object(
                    sensors, "load_registry", return_value=(self.devices, self.model)
                ),
            ):
                self.assertEqual(
                    service.handle(op)["error_code"], "history_not_authorized"
                )
                previous = query(first)["chart_jpeg"]
                self.assertEqual(query(second)["chart_jpeg"], previous)
                digest = hashlib.sha256(base64.b64decode(previous)).hexdigest()
                save({"silaoshi": bindings["silaoshi"]})
                self.assertEqual(query(first)["error_code"], "history_not_authorized")
                self.assertEqual(
                    service.handle(
                        dict(op="chart", digest=digest, history_token=first)
                    )["error_code"],
                    "history_not_authorized",
                )
                self.assertEqual(query(second)["chart_jpeg"], previous)
                self.assertTrue(service.handle({"op": "list"})["ok"])
                self.assertTrue(
                    self.tick(lambda p: {"result": {"hasMore": False, "logs": []}})
                )
                with self.db() as db:
                    self.assertEqual(
                        db.execute(
                            "SELECT next_ms FROM progress WHERE device_id=%s",
                            (self.devices[0]["device_id"],),
                        ).fetchone()[0],
                        self.now,
                    )
                save(bindings)
                self.assertTrue(query(first)["ok"])

    def test_export_repairs_only_after_cloud_check_and_retains_unit_provenance(self):
        device = self.devices[0]
        did, area = device["device_id"], device["area"]
        key = (did, "temp_current", self.start + MINUTE)
        records = {key: (area, 210, 21, "℃")}
        with self.db() as db:
            write_rows(db, [(*key, area, 210, None, None)], "cloud")
            with self.assertRaisesRegex(ValueError, "cloud_window_unchecked"):
                reconcile(db, records, {area: did}, apply=True)
            cover(db, did, area, self.start, self.end, "cloud")
            result = reconcile(db, records, {area: did}, apply=True)
            self.assertEqual((result["added"], result["unit_confirmed"]), (0, 1))
            self.assertEqual(
                db.execute(
                    "SELECT source FROM observations WHERE device_id=%s", (did,)
                ).fetchone()[0],
                "cloud+" + SOURCE,
            )
            self.assertEqual(
                reconcile(db, records, {area: did}, apply=True)["unit_confirmed"], 0
            )

    def test_updated_relocation_clips_old_observations_and_coverage(self):
        device = self.devices[0]
        old = device["area"]
        moved = self.start + 30 * MINUTE

        def page(path):
            points = (
                [moved - 1, moved, moved + 1] if device["device_id"] in path else []
            )
            return {
                "result": {
                    "hasMore": False,
                    "logs": [
                        dict(eventTime=ms, code="humidity_value", value=420)
                        for ms in points
                    ],
                }
            }

        self.assertTrue(self.tick(page))
        device["area"] = "新区域" + self.prefix
        device["history_areas"] = [
            dict(from_ms=0, area=old),
            dict(from_ms=moved, area=device["area"]),
        ]
        old_result, new_result = read_history(
            [old, device["area"]],
            "2026-11-28",
            self.devices,
            self.model,
            at="00:30",
            database=self.db,
        )["devices"]
        self.assertEqual(old_result["metrics"]["humidity_value"]["count"], 1)
        self.assertEqual(
            old_result["metrics"]["humidity_value"]["at_minute"]["coverage"],
            "unassigned",
        )
        self.assertEqual(new_result["metrics"]["humidity_value"]["count"], 0)
        self.assertEqual(
            new_result["metrics"]["humidity_value"]["at_minute"]["coverage"], "pending"
        )

    def test_first_failed_window_retains_unread_tail_until_recovery(self):
        device = self.devices[0]
        attempts = []

        def read(path):
            query = parse_qs(urlsplit(path).query)
            attempts.append(int(query["start_time"][0]))
            if len(attempts) == 1:
                raise sensors.QueryError("涂鸦 HTTP 503。")
            return {"result": {"hasMore": False, "logs": []}}

        def run(now):
            return run_cycle(
                read,
                [device],
                self.model,
                now=now,
                retention=60 * MINUTE,
                overlap=MINUTE,
                window=20 * MINUTE,
                database=self.db,
                log=self.logs.append,
            )

        self.assertFalse(run(self.now))
        failed = next(r for r in self.logs if r["status"] == "failed")
        self.assertEqual(
            (failed["start_ms"], failed["end_ms"], failed["remaining_until_ms"]),
            (self.start, self.start + 20 * MINUTE, self.now),
        )
        self.assertTrue(run(self.now + MINUTE))
        self.assertEqual(attempts[:2], [self.start, self.start + MINUTE])
        with self.db() as db:
            self.assertEqual(
                db.execute(
                    "SELECT start_ms,end_ms FROM coverage WHERE device_id=%s AND source='expired'",
                    (device["device_id"],),
                ).fetchall(),
                [(self.start, self.start + MINUTE)],
            )
            self.assertEqual(
                db.execute(
                    "SELECT next_ms FROM progress WHERE device_id=%s",
                    (device["device_id"],),
                ).fetchone()[0],
                self.now + MINUTE,
            )
