# -*- coding: utf-8 -*-
"""Application settings are split from project files and must keep working."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from isoxya.ai.config import DEFAULT_AI_CONFIG
from isoxya.settings import (
    ai_settings, recorder_preferences, storage, ui_preferences,
)
from isoxya.settings.defaults import (
    APP_SETTINGS_PATH, DEFAULT_EXECUTION_CONFIG, DEFAULT_PROJECT_CONFIG,
    DEFAULT_RECORDER_IGNORE_ACTIONS, DEFAULT_SELECTORS,
    DEFAULT_UI_PREFERENCES, DEFAULT_VARIABLES,
)
from isoxya.settings.execution import strip_execution_settings
from tests.support import DEFAULT_WEBDRIVER_CONFIG


class DefaultsTest(unittest.TestCase):
    def test_defaults_are_complete(self):
        self.assertEqual(DEFAULT_PROJECT_CONFIG["browser"], "Builtin")
        self.assertEqual(DEFAULT_PROJECT_CONFIG["browser_type"], "builtin")
        self.assertEqual(DEFAULT_PROJECT_CONFIG["builtin_profile"], "Default")
        self.assertIn("default_selector", DEFAULT_PROJECT_CONFIG)
        for key in (
                "max_loop_iterations", "run_timeout", "run_journal",
                "failure_snapshots"):
            self.assertIn(key, DEFAULT_EXECUTION_CONFIG)
            self.assertIn(key, DEFAULT_WEBDRIVER_CONFIG)
        self.assertNotIn("browser", DEFAULT_EXECUTION_CONFIG)
        self.assertEqual(
            strip_execution_settings(DEFAULT_WEBDRIVER_CONFIG),
            DEFAULT_PROJECT_CONFIG)
        self.assertIn("XPath", DEFAULT_SELECTORS)
        self.assertIn("target_url", DEFAULT_VARIABLES)
        self.assertTrue(APP_SETTINGS_PATH.endswith("app_settings.json"))
        self.assertTrue(
            DEFAULT_UI_PREFERENCES["show_variable_thumbnails"])
        self.assertEqual(DEFAULT_UI_PREFERENCES["eyedropper_selector"], "")
        self.assertFalse(DEFAULT_UI_PREFERENCES["debug_options"])
        self.assertEqual(DEFAULT_UI_PREFERENCES["webhook_port"], 8765)
        self.assertEqual(DEFAULT_AI_CONFIG["provider"], "ollama")
        self.assertEqual(DEFAULT_AI_CONFIG["temperature"], 0.3)
        self.assertEqual(
            set(DEFAULT_RECORDER_IGNORE_ACTIONS),
            {"Hover_Coordinates", "Hover_Over_Element", "Scroll_by_Pixels"})


class AppSettingsStorageTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = os.path.join(self.directory.name, "app_settings.json")
        self.patch = patch.object(storage, "APP_SETTINGS_PATH", self.path)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_missing_file_reads_as_empty(self):
        self.assertEqual(storage.read_app_settings(), {})

    def test_corrupt_file_is_not_fatal(self):
        Path(self.path).write_text("{broken", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(storage.read_app_settings(), {})
            self.assertEqual(storage.load_app_settings(),
                             DEFAULT_EXECUTION_CONFIG)

    def test_execution_section_round_trips_and_preserves_ai(self):
        Path(self.path).write_text(
            json.dumps({"ai_config": {"provider": "google"}}),
            encoding="utf-8")
        self.assertTrue(storage.save_app_settings({
            "browser": "Firefox", "run_timeout": 30}))
        data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertEqual(data["webdriver_config"], {"run_timeout": 30})
        self.assertEqual(data["ai_config"], {"provider": "google"})
        if os.name != "nt":
            self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

        loaded = storage.load_app_settings()
        self.assertEqual(loaded["run_timeout"], 30)
        self.assertNotIn("browser", loaded)

    def test_flat_settings_are_ignored(self):
        Path(self.path).write_text(
            json.dumps({"browser": "Chromium", "run_timeout": 45}),
            encoding="utf-8")
        self.assertEqual(storage.load_app_settings(),
                         DEFAULT_EXECUTION_CONFIG)

    def test_removed_verbose_logging_setting_is_stripped(self):
        Path(self.path).write_text(
            json.dumps({"webdriver_config": {
                "browser": "Chromium", "verbose_logging": True}}),
            encoding="utf-8")
        loaded = storage.load_app_settings()
        self.assertNotIn("verbose_logging", loaded)
        self.assertNotIn("browser", loaded)
        self.assertTrue(storage.save_app_settings({
            "browser": "Chromium", "run_timeout": 20,
            "verbose_logging": True}))
        data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertNotIn("verbose_logging", data["webdriver_config"])
        self.assertNotIn("browser", data["webdriver_config"])
        self.assertEqual(data["webdriver_config"]["run_timeout"], 20)

    def test_ui_preferences_do_not_leak_into_the_webdriver_config(self):
        Path(self.path).write_text(
            json.dumps({"ui_preferences": {
                "show_variable_thumbnails": False}}),
            encoding="utf-8")
        loaded = storage.load_app_settings()
        self.assertEqual(loaded, DEFAULT_EXECUTION_CONFIG)
        self.assertNotIn("ui_preferences", loaded)

    def test_recent_projects_do_not_leak_into_the_execution_config(self):
        Path(self.path).write_text(
            json.dumps({"recent_projects": ["/tmp/demo.isy"]}),
            encoding="utf-8")
        loaded = storage.load_app_settings()
        self.assertEqual(loaded, DEFAULT_EXECUTION_CONFIG)
        self.assertNotIn("recent_projects", loaded)

    def test_flat_settings_are_ignored_with_recent_projects(self):
        Path(self.path).write_text(
            json.dumps({
                "browser": "Chromium",
                "run_timeout": 45,
                "recent_projects": ["/tmp/demo.isy"],
            }),
            encoding="utf-8")
        self.assertEqual(storage.load_app_settings(),
                         DEFAULT_EXECUTION_CONFIG)

    def test_saving_writes_only_execution_settings_in_its_section(self):
        Path(self.path).write_text(
            json.dumps({"recent_projects": ["/tmp/demo.isy"]}),
            encoding="utf-8")
        self.assertTrue(storage.save_app_settings({"run_timeout": 60}))
        data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertEqual(data["webdriver_config"]["run_timeout"], 60)
        self.assertEqual(data["recent_projects"],
                         ["/tmp/demo.isy"])

    def test_ui_preferences_round_trip_and_preserve_other_sections(self):
        Path(self.path).write_text(
            json.dumps({"ai_config": {"provider": "google"}}),
            encoding="utf-8")
        self.assertTrue(ui_preferences.save_ui_preferences(
            {"show_variable_thumbnails": False, "debug_options": False}))
        data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertEqual(
            data["ui_preferences"],
            {"show_variable_thumbnails": False, "debug_options": False,
             "run_in_background": False, "eyedropper_selector": "",
             "webhook_port": 8765})
        self.assertEqual(data["ai_config"], {"provider": "google"})
        self.assertFalse(
            ui_preferences.load_ui_preferences()["show_variable_thumbnails"])
        self.assertFalse(
            ui_preferences.load_ui_preferences()["debug_options"])

    def test_ui_preferences_default_when_missing_or_invalid(self):
        self.assertTrue(
            ui_preferences.load_ui_preferences()["show_variable_thumbnails"])
        Path(self.path).write_text(
            json.dumps({"ui_preferences": {
                "show_variable_thumbnails": "no",
                "debug_options": "no",
            }}),
            encoding="utf-8")
        loaded = ui_preferences.load_ui_preferences()
        self.assertTrue(loaded["show_variable_thumbnails"])
        self.assertFalse(loaded["debug_options"])

    def test_the_eyedropper_selector_follows_the_project_until_chosen(self):
        self.assertEqual(ui_preferences.eyedropper_selector(None, "CSS Selector"),
                         "CSS Selector")
        self.assertEqual(ui_preferences.eyedropper_selector({}, "ID"), "ID")
        self.assertEqual(
            ui_preferences.eyedropper_selector(
                {"eyedropper_selector": "Name"}, "CSS Selector"),
            "Name")

    def test_the_eyedropper_selector_is_saved_without_touching_actions(self):
        self.assertTrue(ui_preferences.save_ui_preferences(
            {"eyedropper_selector": "css selector",
             "show_variable_thumbnails": False}))
        data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertEqual(data["ui_preferences"]["eyedropper_selector"],
                         "CSS Selector")
        self.assertEqual(data["ui_preferences"]["show_variable_thumbnails"],
                         False)
        loaded = ui_preferences.load_ui_preferences()
        self.assertEqual(
            ui_preferences.eyedropper_selector(loaded, "XPath"),
            "CSS Selector")

    def test_a_damaged_eyedropper_selector_falls_back_to_the_project(self):
        Path(self.path).write_text(
            json.dumps({"ui_preferences": {
                "eyedropper_selector": "made-up method"}}),
            encoding="utf-8")
        loaded = ui_preferences.load_ui_preferences()
        self.assertEqual(loaded["eyedropper_selector"], "")
        self.assertEqual(
            ui_preferences.eyedropper_selector(loaded, "CSS Selector"),
            "CSS Selector")

    def test_the_recorder_mode_defaults_to_normal_and_ignores_damage(self):
        self.assertEqual(ui_preferences.recorder_mode(None), "normal")
        self.assertEqual(ui_preferences.recorder_mode({}), "normal")
        self.assertEqual(
            ui_preferences.recorder_mode({"recorder_mode": "coordinates"}),
            "coordinates")
        self.assertEqual(
            ui_preferences.recorder_mode({"recorder_mode": "made up"}),
            "normal")

    def test_the_recorder_mode_is_saved_and_read_back(self):
        self.assertTrue(ui_preferences.save_ui_preferences(
            {"recorder_mode": "coordinates",
             "show_variable_thumbnails": False}))
        loaded = ui_preferences.load_ui_preferences()
        self.assertEqual(loaded["recorder_mode"], "coordinates")
        self.assertEqual(ui_preferences.recorder_mode(loaded), "coordinates")
        self.assertFalse(loaded["show_variable_thumbnails"])

    def test_running_in_the_background_is_off_until_chosen(self):
        self.assertFalse(ui_preferences.background_mode_enabled(None))
        self.assertFalse(ui_preferences.background_mode_enabled({}))
        self.assertFalse(ui_preferences.load_ui_preferences()[
            "run_in_background"])

    def test_the_background_choice_is_saved_and_read_back(self):
        self.assertTrue(ui_preferences.save_ui_preferences(
            {"run_in_background": True}))
        loaded = ui_preferences.load_ui_preferences()
        self.assertTrue(loaded["run_in_background"])
        self.assertTrue(ui_preferences.background_mode_enabled(loaded))
        # Other preferences are untouched by it.
        self.assertTrue(loaded["show_variable_thumbnails"])

    def test_a_damaged_background_choice_falls_back_to_off(self):
        Path(self.path).write_text(
            json.dumps({"ui_preferences": {"run_in_background": "yes"}}),
            encoding="utf-8")
        self.assertFalse(
            ui_preferences.load_ui_preferences()["run_in_background"])
        self.assertTrue(ui_preferences.save_ui_preferences(
            {"run_in_background": "yes"}))
        data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertIs(data["ui_preferences"]["run_in_background"], False)

    def test_the_webhook_port_is_saved_and_bounded(self):
        self.assertEqual(ui_preferences.webhook_port(None), 8765)
        self.assertEqual(ui_preferences.webhook_port({}), 8765)
        self.assertEqual(
            ui_preferences.webhook_port({"webhook_port": "9000"}), 9000)
        self.assertEqual(
            ui_preferences.webhook_port({"webhook_port": 80}), 8765)
        self.assertEqual(
            ui_preferences.webhook_port({"webhook_port": 70000}), 8765)
        self.assertTrue(ui_preferences.save_ui_preferences(
            {"webhook_port": 9010}))
        loaded = ui_preferences.load_ui_preferences()
        self.assertEqual(loaded["webhook_port"], 9010)
        self.assertEqual(ui_preferences.webhook_port(loaded), 9010)

    def test_debug_options_default_to_hidden(self):
        self.assertFalse(ui_preferences.debug_options_enabled(None))
        self.assertFalse(ui_preferences.debug_options_enabled({}))
        self.assertFalse(ui_preferences.debug_options_enabled(
            {"debug_options": False}))
        self.assertTrue(ui_preferences.debug_options_enabled(
            {"debug_options": True}))

    def test_variable_thumbnail_helper_defaults_to_visible(self):
        self.assertTrue(ui_preferences.variable_thumbnails_enabled(None))
        self.assertTrue(ui_preferences.variable_thumbnails_enabled({}))
        self.assertFalse(ui_preferences.variable_thumbnails_enabled(
            {"show_variable_thumbnails": False}))

    def test_recorder_filters_use_defaults_when_missing(self):
        self.assertEqual(
            recorder_preferences.load_recorder_ignore_actions(),
            sorted(DEFAULT_RECORDER_IGNORE_ACTIONS))
        Path(self.path).write_text(
            json.dumps({"recorder_preferences": {}}),
            encoding="utf-8")
        self.assertEqual(
            recorder_preferences.load_recorder_ignore_actions(),
            sorted(DEFAULT_RECORDER_IGNORE_ACTIONS))

    def test_explicitly_empty_recorder_filters_are_kept(self):
        self.assertTrue(
            recorder_preferences.save_recorder_ignore_actions([]))
        self.assertEqual(
            recorder_preferences.load_recorder_ignore_actions(), [])

    def test_recorder_filters_are_application_preferences(self):
        self.assertTrue(recorder_preferences.save_recorder_ignore_actions(
            ["Press_Key", "Type_Text", "Press_Key"]))
        data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertEqual(
            data["recorder_preferences"]["ignore_actions"],
            ["Press_Key", "Type_Text"])
        self.assertEqual(
            recorder_preferences.load_recorder_ignore_actions(),
            ["Press_Key", "Type_Text"])

    def test_ai_settings_round_trip(self):
        self.assertTrue(ai_settings.save_ai_settings(
            {"provider": "google", "model": "gemini"}))
        data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertEqual(data["ai_config"]["provider"], "google")
        loaded = ai_settings.load_ai_settings()
        self.assertEqual(loaded["provider"], "google")
        self.assertEqual(loaded["model"], "gemini")


if __name__ == "__main__":
    unittest.main()
