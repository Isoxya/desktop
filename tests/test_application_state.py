# -*- coding: utf-8 -*-
"""Application state is separate from the open project's state."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from webstudio.app.application_state import ApplicationState
from webstudio.settings import storage
from webstudio.settings.defaults import DEFAULT_WEBDRIVER_CONFIG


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
        self.assertEqual(state.webdriver_config, DEFAULT_WEBDRIVER_CONFIG)
        self.assertIn("provider", state.ai_config)
        self.assertTrue(
            state.ui_preferences["show_variable_thumbnails"])

    def test_webdriver_changes_are_saved_and_keep_dict_identity(self):
        state = ApplicationState()
        live = state.webdriver_config
        self.assertTrue(state.save_webdriver_config({"browser": "Firefox"}))
        self.assertIs(state.webdriver_config, live)
        self.assertEqual(live["browser"], "Firefox")

        data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertEqual(data["webdriver_config"]["browser"], "Firefox")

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
        first.save_webdriver_config({"browser": "Chromium"})
        first.save_ai_config({"provider": "google", "model": "gemini"})
        first.save_ui_preferences({"show_variable_thumbnails": False})

        second = ApplicationState()
        self.assertEqual(second.webdriver_config["browser"], "Chromium")
        self.assertEqual(second.ai_config["model"], "gemini")
        self.assertFalse(
            second.ui_preferences["show_variable_thumbnails"])


if __name__ == "__main__":
    unittest.main()
