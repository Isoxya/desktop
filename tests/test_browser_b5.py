# -*- coding: utf-8 -*-
"""B5: locator testing, built-in project settings and legacy configs."""

import json
import tempfile
import unittest
from pathlib import Path

from webstudio.actions.registry import ACTION_SCHEMA
from webstudio.browser.config import normalize_project_config
from webstudio.browser.locator_probe import (
    LocatorProbeError, describe_probe, probe_locator,
)
from webstudio.project.persistence import load_app_state, load_project_config
from webstudio.project.persistence import save_app_state
from webstudio.settings.defaults import DEFAULT_PROJECT_CONFIG


class NormalizeProjectConfigTest(unittest.TestCase):
    def test_external_choices_become_builtin(self):
        config = normalize_project_config({
            "browser": "Chrome",
            "browser_type": "system",
            "browser_app_id": "com.google.Chrome",
            "browser_exec": "google-chrome",
            "profile": "Profile 1",
            "builtin_profile": "Seller",
            "default_selector": "css selector",
            "wait_timeout": 12,
        })
        self.assertEqual(config["browser"], "Builtin")
        self.assertEqual(config["browser_type"], "builtin")
        self.assertEqual(config["builtin_profile"], "Seller")
        self.assertEqual(config["default_selector"], "CSS Selector")
        self.assertEqual(config["wait_timeout"], 12)
        for key in ("profile", "browser_app_id", "browser_exec"):
            self.assertNotIn(key, config)

    def test_unsupported_values_fall_back_safely(self):
        config = normalize_project_config({
            "browser": "Firefox",
            "browser_type": "flatpak",
            "builtin_profile": "   ",
            "default_selector": "made-up method",
        })
        self.assertEqual(config["builtin_profile"], "Default")
        self.assertEqual(config["default_selector"], "XPath")

    def test_missing_or_invalid_config_gets_defaults(self):
        for value in (None, [], "Chrome"):
            config = normalize_project_config(value)
            self.assertEqual(config["browser"], "Builtin")
            self.assertEqual(config["browser_type"], "builtin")
            self.assertEqual(config["builtin_profile"], "Default")
            self.assertEqual(config["default_selector"], "XPath")


class LegacyProjectConfigTest(unittest.TestCase):
    def test_legacy_json_with_external_browser_loads_as_builtin(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.webstudio"
            path.write_text(json.dumps({
                "actions": [],
                "variables": {},
                "webdriver_config": {
                    "browser": "Firefox",
                    "browser_type": "flatpak",
                    "browser_app_id": "org.mozilla.firefox",
                    "browser_exec": "firefox",
                    "profile": "Default",
                    "default_selector": "CSS Selector",
                    "wait_timeout": 7,
                },
            }), encoding="utf-8")
            actions, _variables, config, _locked, _chat = load_app_state(
                str(path), {}, DEFAULT_PROJECT_CONFIG)
            self.assertEqual(actions, [])
            self.assertEqual(config["browser"], "Builtin")
            self.assertEqual(config["browser_type"], "builtin")
            self.assertEqual(config["builtin_profile"], "Default")
            self.assertEqual(config["default_selector"], "CSS Selector")
            self.assertEqual(config["wait_timeout"], 7)
            self.assertNotIn("profile", config)
            self.assertNotIn("browser_app_id", config)
            self.assertNotIn("browser_exec", config)

    def test_saving_strips_external_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "clean.webstudio"
            self.assertTrue(save_app_state(
                str(path), [], {}, {
                    "browser": "Chrome",
                    "browser_type": "system",
                    "browser_app_id": "com.google.Chrome",
                    "browser_exec": "google-chrome",
                    "profile": "Work",
                    "default_selector": "ID",
                }))
            config = load_project_config(str(path), DEFAULT_PROJECT_CONFIG)
            self.assertEqual(config["browser"], "Builtin")
            self.assertEqual(config["browser_type"], "builtin")
            self.assertEqual(config["builtin_profile"], "Default")
            self.assertEqual(config["default_selector"], "ID")
            for key in ("profile", "browser_app_id", "browser_exec"):
                self.assertNotIn(key, config)


class _Element:
    def __init__(self, text="", visible=True, tag="button"):
        self.text = text
        self._visible = visible
        self.tag_name = tag

    def is_displayed(self):
        return self._visible


class _Driver:
    IS_BUILTIN = True

    def __init__(self, elements=None, error=None):
        self.elements = list(elements or [])
        self.error = error
        self.seen = None

    def find_elements(self, by, value):
        self.seen = (by, value)
        if self.error is not None:
            raise self.error
        return list(self.elements)


class _Parent:
    def __init__(self, driver=None):
        self.active_driver = driver


class ProbeTest(unittest.TestCase):
    def test_driver_probe_reports_count_text_and_visibility(self):
        driver = _Driver([
            _Element("Buy now", True, "button"),
            _Element("Buy later", False, "button"),
        ])
        result = probe_locator(_Parent(driver), "CSS Selector", "button")
        self.assertEqual(driver.seen, ("css selector", "button"))
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["text"], "Buy now")
        self.assertEqual(result["tag"], "button")
        self.assertTrue(result["visible"])
        title, detail = describe_probe(result)
        self.assertEqual(title, "2 matches")
        self.assertIn("First match: <button> Buy now", detail)
        self.assertIn("Visible", detail)

    def test_zero_matches_is_not_an_error(self):
        result = probe_locator(
            _Parent(_Driver([])), "XPath", "//missing")
        self.assertEqual(result["count"], 0)
        title, detail = describe_probe(result)
        self.assertEqual(title, "No matches")
        self.assertIn("closed shadow roots", detail)

    def test_backend_error_text_is_preserved(self):
        class InvalidSelectorException(Exception):
            pass

        driver = _Driver(error=InvalidSelectorException("bad selector"))
        with self.assertRaises(LocatorProbeError) as raised:
            probe_locator(_Parent(driver), "CSS Selector", "//[")
        self.assertIn("Built-in browser", str(raised.exception))
        self.assertIn("InvalidSelectorException", str(raised.exception))
        self.assertIn("bad selector", str(raised.exception))

    def test_no_open_page_has_actionable_error(self):
        with self.assertRaises(LocatorProbeError) as raised:
            probe_locator(_Parent(), "XPath", "//button")
        self.assertIn("Open the Browser panel", str(raised.exception))

    def test_empty_value_is_rejected(self):
        with self.assertRaises(LocatorProbeError):
            probe_locator(_Parent(_Driver()), "XPath", "   ")

    def test_describe_handles_single_match_and_empty_text(self):
        title, detail = describe_probe({
            "count": 1, "tag": "div", "text": "", "visible": False})
        self.assertEqual(title, "1 match")
        self.assertIn("<div> (no visible text)", detail)
        self.assertIn("Not visible", detail)


class BrowserUiStructureTest(unittest.TestCase):
    def test_locator_editor_has_a_live_test_row(self):
        source = (Path(__file__).resolve().parent.parent / "webstudio" /
                  "actions" / "ui" / "dialog_views.py").read_text(
                      encoding="utf-8")
        for needle in (
            "class LocatorTextView", "LOCATOR_VALUE_STRATEGIES",
            "probe_locator", "describe_probe", "status_row",
            "def _test_locator", "Testing does not start a browser",
        ):
            self.assertIn(needle, source)
        dialog = (Path(__file__).resolve().parent.parent / "webstudio" /
                  "actions" / "ui" / "action_dialog.py").read_text(
                      encoding="utf-8")
        self.assertIn("LocatorTextView", dialog)
        self.assertIn('getattr(view, "extra_rows", ())', dialog)

    def test_normal_configure_has_no_external_browser_controls(self):
        source = (Path(__file__).resolve().parent.parent / "webstudio" /
                  "settings" / "ui" / "forms" / "browser_profile" /
                  "layout.py").read_text(encoding="utf-8")
        self.assertIn('set_title("Built-in Browser")', source)
        self.assertIn('set_title("Built-in Profile")', source)
        self.assertIn("page.add(browser_group)", source)
        self.assertNotIn("self.browser_group.add(self.browser_dropdown)",
                         source)
        self.assertNotIn("flatpak_group", source)
        self.assertNotIn("override_box", source)
        self.assertNotIn("run_shell_cmd", source)
        profiles = (Path(__file__).resolve().parent.parent / "webstudio" /
                    "settings" / "ui" / "forms" / "browser_profile" /
                    "profiles.py").read_text(encoding="utf-8")
        self.assertNotIn("Imported profiles for the selected browser",
                         profiles)
        self.assertIn("if self.mode == self.MODE_PROJECT:", profiles)

    def test_action_descriptions_state_builtin_limits(self):
        self.assertNotIn("Open_New_Window", ACTION_SCHEMA)
        open_tab = ACTION_SCHEMA["Open_New_Tab"]
        self.assertNotIn("external", open_tab.notes.lower())
        self.assertIn("blank browser tab", open_tab.summary)
        close_tab = ACTION_SCHEMA["Close_Tab"]
        self.assertNotIn("external", close_tab.notes.lower())
        self.assertIn("built-in", close_tab.notes.lower())

        upload = ACTION_SCHEMA["Upload_File"].notes
        self.assertIn("run's virtual filesystem", upload)
        self.assertIn("several files are not supported", upload)
        download = ACTION_SCHEMA["Wait_for_Download"].notes
        self.assertIn("blob", download)
        self.assertIn("built-in browser", download)
        idle = ACTION_SCHEMA["Wait_for_Network_Idle"].notes
        self.assertIn("WebSocket", idle)
        self.assertIn("best effort", idle)
        frame = ACTION_SCHEMA["Switch_to_Frame"].notes
        self.assertIn("cross-origin", frame)

        locator_help = ACTION_SCHEMA["Double_Click_Element"].param(
            "locator_strategy").help
        self.assertIn("Same-origin", locator_help)
        self.assertIn("cross-origin", locator_help)
        value_help = ACTION_SCHEMA["Double_Click_Element"].param(
            "locator_value").help
        self.assertIn("Use Test", value_help)


if __name__ == "__main__":
    unittest.main()
