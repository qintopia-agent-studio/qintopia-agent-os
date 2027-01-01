"""Isolated registration and execution. No provider, channel or live Profile."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_qintopia_tools import load_plugin, write_fixture


class Registry:
    def __init__(self):
        self.tools = {}

    def register_tool(self, **tool):
        self.tools[tool["name"]] = tool


class WeatherAccess(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write_fixture(root)
        self.path = root / "permission"
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "QINTOPIA_PROFILE_ID": "erhua",
                    "QINTOPIA_KB_INDEX_DIR": str(root),
                    "QINTOPIA_ERHUA_WEATHER_ACCESS_FILE": str(self.path),
                },
                clear=True,
            )
        )
        self.plugin = load_plugin()
        self.weather = self.plugin.QINTOPIA_WEATHER_TOOL
        self.core = self.plugin._qintopia_weather_plugin()
        self.query = Mock(return_value='{"success":true,"reading":0}')
        self.core.handle_qintopia_weather_lookup = self.query

    def mount(self):
        ctx = Registry()
        self.plugin.register(ctx)
        return ctx.tools

    def permit(self, state):
        staged = self.path.with_suffix(".tmp")
        staged.write_text(state + "\n")
        staged.chmod(0o600)
        staged.replace(self.path)

    def assert_denied(self, tool):
        self.assertFalse(tool["check_fn"]())
        result = json.loads(tool["handler"]({"profile": "erhua", "enabled": True}))
        self.assertIs(result["authorized"], False)
        self.assertNotIn("reading", result)

    def test_mount_pause_revoke_unmount_remount(self):
        original = self.mount()
        tool = original[self.weather]
        self.assert_denied(tool)
        self.permit("enabled")
        self.assertTrue(tool["check_fn"]())
        self.assertTrue(json.loads(tool["handler"]({}))["success"])
        self.permit("paused")
        self.assert_denied(tool)
        self.permit("enabled")
        self.assertTrue(json.loads(tool["handler"]({}))["success"])
        self.permit("revoked")
        self.assert_denied(tool)
        os.environ["QINTOPIA_ERHUA_WEATHER_MOUNT"] = "0"
        without = self.mount()
        self.assertEqual(set(original) - {self.weather}, set(without))
        gis = without["qintopia_gis_location_lookup"]["handler"]
        self.assertTrue(json.loads(gis({"query": "1 栋"}))["success"])
        self.assert_denied(tool)
        os.environ["QINTOPIA_ERHUA_WEATHER_MOUNT"] = "1"
        new = self.mount()[self.weather]
        self.assert_denied(new)
        self.permit("enabled")
        self.assert_denied(tool)
        self.assertTrue(json.loads(new["handler"]({}))["success"])
        self.assertEqual(self.query.call_count, 3)

    def test_profile_changes_and_untrusted_files_fail_closed(self):
        tool = self.mount()[self.weather]
        self.permit("enabled")
        with patch.dict(os.environ, {"QINTOPIA_PROFILE_ID": "xiaoman"}):
            self.assert_denied(tool)
        self.path.chmod(0o644)
        self.assert_denied(tool)
        self.permit("Enabled")
        self.assert_denied(tool)
        self.permit("enabled")
        link = self.path.with_suffix(".symlink")
        link.symlink_to(self.path)
        os.environ["QINTOPIA_ERHUA_WEATHER_ACCESS_FILE"] = str(link)
        self.assert_denied(tool)
        self.query.assert_not_called()

    def test_gate_cannot_be_replaced_by_shared_space_permission(self):
        self.permit("enabled")
        os.environ["QIWE_SPACE_TURN_POLICY_ENFORCEMENT_ENABLED"] = "1"
        policy = Mock()
        self.plugin._SPACE_TURN_POLICY_PLUGIN = policy
        policy.authorize_space_turn_capability.return_value = {"authorized": False}
        tool = self.mount()[self.weather]
        self.assertFalse(json.loads(tool["handler"]({}))["authorized"])
        policy.authorize_space_turn_capability.assert_called_with("erhua.knowledge.public")
        policy.authorize_space_turn_capability.return_value = {"authorized": True}
        self.permit("revoked")
        self.assert_denied(tool)
        self.query.assert_not_called()

    def test_withdrawn_in_flight_discards_result_even_after_new_grant(self):
        self.permit("enabled")
        tool = self.mount()[self.weather]

        def withdraw(_):
            self.permit("revoked")
            self.permit("enabled")
            return '{"success":true,"reading":42}'

        self.query.side_effect = withdraw
        result = json.loads(tool["handler"]({}))
        self.assertFalse(result["authorized"])
        self.assertNotIn("reading", result)
        self.query.assert_called_once()

    def test_other_profile_does_not_inherit_erhua_switch(self):
        os.environ["QINTOPIA_PROFILE_ID"] = "xiaoqin"
        os.environ["QINTOPIA_ERHUA_WEATHER_MOUNT"] = "0"
        tool = self.mount()[self.weather]
        self.assertTrue(json.loads(tool["handler"]({}))["success"])
        self.query.assert_called_once()
