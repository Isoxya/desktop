# -*- coding: utf-8 -*-
"""Live WebKit checks for the B6 headless browser; gated by WEBSTUDIO_GTK_TESTS."""

import contextlib
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from webstudio.cli import (
    _import_runtime, _load_project, _load_subflows, _project_hash,
    run_project,
)
from webstudio.actions.runtime.execution.journal import (
    RunJournal, discard_journal, load_journal,
)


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

    def _journal_for(self, path, project_hash=None, subflow_library=None):
        """Create a durable journal with the first action already done."""
        runtime = _import_runtime()
        (actions, variables, config, _locked, _chat,
         inputs, outputs) = _load_project(path)
        config = runtime["normalize_project_config"](
            runtime["strip_execution_settings"](config))
        subflows = _load_subflows(subflow_library)
        if project_hash is None:
            project_hash = _project_hash(
                runtime, actions, variables, config, inputs, outputs,
                subflows)
        journal = RunJournal(
            path, project_hash, "resume-run", len(actions), durable=True)
        journal.start(variables)
        journal.record_action(0, actions[0], variables)
        return journal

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

    def test_headless_run_writes_a_json_report(self):
        path = self._write_project([
            {"id": "a1", "name": "Comment", "content": "hello"},
        ])
        report_path = path + ".report.json"
        try:
            exit_code = run_project(
                path, report_events=False, report_path=report_path)
            self.assertEqual(exit_code, 0)
            with open(report_path, "r", encoding="utf-8") as handle:
                report = json.load(handle)
            self.assertEqual(report["status"], "success")
            self.assertEqual(report["completed_count"], 1)
        finally:
            os.unlink(path)
            if os.path.exists(report_path):
                os.unlink(report_path)

    def test_headless_json_output_redacts_secrets(self):
        old_backend = os.environ.get("WEBSTUDIO_SECRET_BACKEND")
        old_secret = os.environ.get("WEBSTUDIO_SECRET_API_KEY")
        os.environ["WEBSTUDIO_SECRET_BACKEND"] = "env"
        os.environ["WEBSTUDIO_SECRET_API_KEY"] = "supersecret"
        path = self._write_project(
            [{"id": "a1", "name": "Comment", "content": "hello"}],
            variables={
                "api_key": {
                    "__webstudio_secret__": {"key": "api_key"},
                },
            })
        report_path = path + ".report.json"
        stdout = io.StringIO()
        try:
            with contextlib.redirect_stdout(stdout):
                exit_code = run_project(
                    path, report_events=False, json_output=True,
                    report_path=report_path)
            self.assertEqual(exit_code, 0)
            text = stdout.getvalue()
            self.assertNotIn("supersecret", text)
            payload = json.loads(text)
            self.assertTrue(payload["ok"])
            self.assertEqual(
                payload["report"]["final_variables"]["api_key"], "***")
            with open(report_path, "r", encoding="utf-8") as handle:
                self.assertNotIn("supersecret", handle.read())
        finally:
            if old_backend is None:
                os.environ.pop("WEBSTUDIO_SECRET_BACKEND", None)
            else:
                os.environ["WEBSTUDIO_SECRET_BACKEND"] = old_backend
            if old_secret is None:
                os.environ.pop("WEBSTUDIO_SECRET_API_KEY", None)
            else:
                os.environ["WEBSTUDIO_SECRET_API_KEY"] = old_secret
            os.unlink(path)
            if os.path.exists(report_path):
                os.unlink(report_path)

    def test_headless_resume_uses_the_journal(self):
        path = self._write_project([
            {"id": "a1", "name": "Comment", "content": "first"},
            {
                "id": "a2", "name": "Set_Variable",
                "assignment": "resumed = yes",
            },
        ])
        report_path = path + ".report.json"
        library = tempfile.TemporaryDirectory()
        self.addCleanup(library.cleanup)
        try:
            self._journal_for(path, subflow_library=library.name)
            exit_code = run_project(
                path, report_events=False, resume=True,
                report_path=report_path, subflow_library=library.name)
            self.assertEqual(exit_code, 0)
            with open(report_path, "r", encoding="utf-8") as handle:
                report = json.load(handle)
            self.assertEqual(
                report["final_variables"].get("resumed"), "yes")
            self.assertIsNone(load_journal(path))
        finally:
            discard_journal(path)
            os.unlink(path)
            if os.path.exists(report_path):
                os.unlink(report_path)

    def test_headless_resume_refuses_a_changed_project(self):
        path = self._write_project([
            {"id": "a1", "name": "Comment", "content": "first"},
            {"id": "a2", "name": "Comment", "content": "second"},
        ])
        try:
            self._journal_for(path, project_hash="not-the-project-hash")
            exit_code = run_project(
                path, report_events=False, resume=True)
            self.assertEqual(exit_code, 2)
            self.assertIsNotNone(load_journal(path))
        finally:
            discard_journal(path)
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
