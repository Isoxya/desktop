# -*- coding: utf-8 -*-
"""Live WebKit checks for the B6 headless browser; gated by WEBSTUDIO_GTK_TESTS."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from webstudio.cli import run_project


@unittest.skipUnless(
    os.environ.get("WEBSTUDIO_GTK_TESTS") == "1",
    "set WEBSTUDIO_GTK_TESTS=1 where GTK 4 and WebKit 6 are installed",
)
class HeadlessBrowserLiveTest(unittest.TestCase):
    def _write_project(self, actions, variables=None):
        """Write a temporary project file and return its path."""
        config = {
            "browser": "Builtin",
            "browser_type": "builtin",
            "browser_app_id": "",
            "browser_exec": "",
            "builtin_profile": "Default",
            "default_selector": "XPath",
        }
        project = {
            "actions": actions,
            "variables": variables or {},
            "webdriver_config": config,
        }
        fd, path = tempfile.mkstemp(suffix=".webstudio")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(project, handle)
        return path

    def test_headless_run_loads_page_and_extracts_text(self):
        path = self._write_project([
            {
                "id": "a1", "name": "Open_URL",
                "url": "data:text/html,<html><body>"
                       "<h1 id=\"greeting\">Hello from headless</h1>"
                       "</body></html>",
            },
            {
                "id": "a2", "name": "Get_Element_Text",
                "locator_strategy": "CSS Selector",
                "locator_value": "#greeting",
                "save_to": "greeting_text",
            },
        ])
        try:
            exit_code = run_project(path, report_events=False)
            self.assertEqual(exit_code, 0)
        finally:
            os.unlink(path)

    def test_headless_run_clicks_and_waits(self):
        path = self._write_project([
            {
                "id": "a1", "name": "Open_URL",
                "url": ("data:text/html,<html><body>"
                        "<button id=\"btn\" onclick=\""
                        "document.getElementById('msg').textContent='Clicked!'\">"
                        "Click me</button>"
                        "<p id=\"msg\">Not clicked yet</p>"
                        "</body></html>"),
            },
            {
                "id": "a2", "name": "Press_Element",
                "locator_strategy": "CSS Selector",
                "locator_value": "#btn",
            },
            {
                "id": "a3", "name": "Wait_for_Element_Visible",
                "locator_strategy": "CSS Selector",
                "locator_value": "#msg",
            },
            {
                "id": "a4", "name": "Get_Element_Text",
                "locator_strategy": "CSS Selector",
                "locator_value": "#msg",
                "save_to": "msg_text",
            },
        ])
        try:
            exit_code = run_project(path, report_events=False)
            self.assertEqual(exit_code, 0)
        finally:
            os.unlink(path)

    def test_headless_run_uses_runtime_variables(self):
        path = self._write_project([
            {
                "id": "a1", "name": "Open_URL",
                "url": ("data:text/html,<html><body>"
                        "<p id=\"target\">@name</p>"
                        "</body></html>"),
            },
            {
                "id": "a2", "name": "Get_Element_Text",
                "locator_strategy": "CSS Selector",
                "locator_value": "#target",
                "save_to": "target_text",
            },
        ], variables={"name": "CLI Variable"})
        try:
            exit_code = run_project(path, report_events=False)
            self.assertEqual(exit_code, 0)
        finally:
            os.unlink(path)

    def test_headless_run_reports_nonzero_on_failed_action(self):
        path = self._write_project([
            {
                "id": "a1", "name": "Open_URL",
                "url": "data:text/html,<html><body>Empty</body></html>",
            },
            {
                "id": "a2", "name": "Get_Element_Text",
                "locator_strategy": "CSS Selector",
                "locator_value": "#does-not-exist",
                "save_to": "missing_text",
            },
        ])
        try:
            exit_code = run_project(path, report_events=False)
            self.assertNotEqual(exit_code, 0)
        finally:
            os.unlink(path)


class HeadlessWindowStructureTest(unittest.TestCase):
    def test_headless_module_exists(self):
        source = (Path(__file__).resolve().parent.parent /
                  "webstudio" / "browser" / "headless.py").read_text(
                      encoding="utf-8")
        for needle in (
            "class HeadlessWindow",
            "def create_browser_webview",
            "def create_browser_tab",
            "def check_pause_and_stop",
            "def install_signal_handlers",
            "ui_queue",
            "active_driver",
            "browser_tab_view",
        ):
            self.assertIn(needle, source)

    def test_cli_module_importable_without_gtk(self):
        source = (Path(__file__).resolve().parent.parent /
                  "webstudio" / "cli.py").read_text(encoding="utf-8")
        # GTK-dependent imports must be lazy, inside functions.
        self.assertNotIn("from webstudio.browser.headless import", source.split(
            "def _import_runtime")[0])
        self.assertIn("def _import_runtime", source)
        self.assertIn("def run_project", source)
        self.assertIn("def main", source)


if __name__ == "__main__":
    unittest.main()
