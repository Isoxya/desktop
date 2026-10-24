# -*- coding: utf-8 -*-
"""Application state is separate from the open project's state."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from webstudio.app.application_state import ApplicationState
from webstudio.ai.config import DEFAULT_AI_CONFIG
from webstudio.settings import storage
from webstudio.settings.defaults import (
    DEFAULT_EXECUTION_CONFIG, DEFAULT_UI_PREFERENCES,
)


class ApplicationStateTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = os.path.join(self.directory.name, "app_settings.json")
        self.patch = patch.object(storage, "APP_SETTINGS_PATH", self.path)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_starts_from_defaults_when_no_file_exists(self):
        state = ApplicationState()
        self.assertEqual(state.webdriver_config, DEFAULT_EXECUTION_CONFIG)
        self.assertNotIn("browser", state.webdriver_config)
        self.assertIn("provider", state.ai_config)
        self.assertTrue(
            state.ui_preferences["show_variable_thumbnails"])
        self.assertFalse(state.ui_preferences["debug_options"])

    def test_reset_to_defaults_keeps_live_dict_identity(self):
        state = ApplicationState()
        state.save_webdriver_config({"run_timeout": 30})
        state.save_ai_config({"provider": "google", "temperature": 1.5})
        state.save_ui_preferences({
            "show_variable_thumbnails": False,
            "debug_options": True,
        })
        refs = (
            state.webdriver_config,
            state.ai_config,
            state.ui_preferences,
        )

        state.reset_to_defaults()

        self.assertIs(state.webdriver_config, refs[0])
        self.assertIs(state.ai_config, refs[1])
        self.assertIs(state.ui_preferences, refs[2])
        self.assertEqual(state.webdriver_config, DEFAULT_EXECUTION_CONFIG)
        self.assertEqual(
            state.ai_config["provider"], DEFAULT_AI_CONFIG["provider"])
        self.assertEqual(
            state.ai_config["temperature"], DEFAULT_AI_CONFIG["temperature"])
        self.assertNotIn("api_key", state.ai_config)
        self.assertEqual(
            state.ui_preferences, DEFAULT_UI_PREFERENCES)
        self.assertFalse(state.ui_preferences["debug_options"])

    def test_execution_changes_are_saved_and_keep_dict_identity(self):
        state = ApplicationState()
        live = state.webdriver_config
        self.assertTrue(state.save_webdriver_config({
            "browser": "Firefox", "run_timeout": 30}))
        self.assertIs(state.webdriver_config, live)
        self.assertNotIn("browser", live)
        self.assertEqual(live["run_timeout"], 30)

        data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertNotIn("browser", data["webdriver_config"])
        self.assertEqual(data["webdriver_config"]["run_timeout"], 30)

    def test_compatibility_preference_updates_backend_selection(self):
        from webstudio.browser import backends

        self.addCleanup(backends.reset_compatibility_mode)
        state = ApplicationState()
        state.save_ui_preferences({
            **DEFAULT_UI_PREFERENCES, "compatibility_mode": True})
        self.assertTrue(backends.compatibility_mode_enabled())

    def test_ui_preferences_are_saved_and_keep_dict_identity(self):
        state = ApplicationState()
        live = state.ui_preferences
        self.assertTrue(state.save_ui_preferences(
            {"show_variable_thumbnails": False}))
        self.assertIs(state.ui_preferences, live)
        self.assertFalse(live["show_variable_thumbnails"])

        data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertFalse(
            data["ui_preferences"]["show_variable_thumbnails"])

    def test_ui_preferences_can_be_applied_before_the_file_write(self):
        state = ApplicationState()
        live = state.ui_preferences
        state.set_ui_preferences({"show_variable_thumbnails": False})
        self.assertIs(state.ui_preferences, live)
        self.assertFalse(live["show_variable_thumbnails"])
        self.assertFalse(os.path.exists(self.path))

        self.assertTrue(state.persist_ui_preferences())
        data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertFalse(
            data["ui_preferences"]["show_variable_thumbnails"])

    def test_ai_changes_are_saved_without_the_removed_format_key(self):
        state = ApplicationState()
        live = state.ai_config
        self.assertTrue(state.save_ai_config(
            {"provider": "google", "model": "gemini", "format": "json"}))
        self.assertIs(state.ai_config, live)
        self.assertEqual(live["provider"], "google")
        # The live dict keeps what the dialog wrote; only the file drops it.
        self.assertIn("format", live)

        data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertNotIn("format", data["ai_config"])

    def test_a_second_instance_reads_what_the_first_saved(self):
        first = ApplicationState()
        first.save_webdriver_config({"browser": "Chromium",
                                     "run_timeout": 45})
        first.save_ai_config({"provider": "google", "model": "gemini"})
        first.save_ui_preferences({"show_variable_thumbnails": False})

        second = ApplicationState()
        self.assertNotIn("browser", second.webdriver_config)
        self.assertEqual(second.webdriver_config["run_timeout"], 45)
        self.assertEqual(second.ai_config["model"], "gemini")
        self.assertFalse(
            second.ui_preferences["show_variable_thumbnails"])


if __name__ == "__main__":
    unittest.main()
