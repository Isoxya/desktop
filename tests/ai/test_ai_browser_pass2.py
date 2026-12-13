# -*- coding: utf-8 -*-
"""Second-pass browser tools: frames, dialogs, screenshots and downloads."""

import importlib
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tests.support import REPO_ROOT

from isoxya.ai.agent.default_prompts import DEFAULT_AGENT_PROMPT
from isoxya.ai.agent.tools import browser_pass2
from isoxya.ai.agent.tools.common import ToolError
from isoxya.ai.agent.tools.specs import tool_specs


def _gtk_available():
    try:
        from gi.repository import WebKit  # noqa: F401
        return True
    except Exception:
        return False


GTK_AVAILABLE = _gtk_available()


class FakeSelectorTools(object):
    def __init__(self, matches=None, tab_id="tab-1"):
        self.matches = matches if matches is not None else [{
            "tag": "div", "visible": True, "name": "Box",
        }]
        self.tab_id = tab_id
        self.calls = []

    def selector_by(self, selector_type):
        return "css selector"

    def describe_selector(self, window, selector, selector_type,
                          max_matches=5):
        self.calls.append((selector, selector_type))
        return {
            "tab": {"id": self.tab_id},
            "match_count": len(self.matches),
            "matches": list(self.matches),
        }


STATE = {
    "index": 0,
    "title": "Example",
    "url": "https://example.test/",
    "profile": "Default",
}

BASE = {"tab_id": "tab-1", "profile": "Default", "anchor": None}


class BrowserPass2PreparationTest(unittest.TestCase):
    def test_modifiers_are_canonicalized(self):
        self.assertEqual(browser_pass2.prepare_modifiers({}), [])
        self.assertEqual(
            browser_pass2.prepare_modifiers(
                {"modifiers": ["Control", "cmd", "Option", "SHIFT"]}),
            ["ctrl", "meta", "alt", "shift"])
        self.assertEqual(
            browser_pass2.prepare_modifiers({"modifiers": "Ctrl+Shift"}),
            ["ctrl", "shift"])
        self.assertEqual(
            browser_pass2.prepare_modifiers(
                {"modifiers": ["ctrl", "control", "ctrl"]}),
            ["ctrl"])
        with self.assertRaises(ToolError):
            browser_pass2.prepare_modifiers({"modifiers": ["hyper"]})
        with self.assertRaises(ToolError):
            browser_pass2.prepare_modifiers({"modifiers": 3})

    def test_frame_preparation_requires_a_target(self):
        with self.assertRaises(ToolError):
            browser_pass2.prepare_frame_action(
                None, {"op": "switch"}, BASE, STATE,
                FakeSelectorTools())
        with self.assertRaises(ToolError):
            browser_pass2.prepare_frame_action(
                None, {"op": "nope"}, BASE, STATE,
                FakeSelectorTools())
        with self.assertRaises(ToolError):
            browser_pass2.prepare_frame_action(
                None, {"op": "switch", "index": -1}, BASE, STATE,
                FakeSelectorTools())

    def test_frame_preparation_describes_each_operation(self):
        tools = FakeSelectorTools([{
            "tag": "iframe", "visible": True, "name": "Editor",
        }])
        listed = browser_pass2.prepare_frame_action(
            None, {"op": "list"}, BASE, STATE, tools)
        self.assertEqual(listed["kind"], "browser_read")
        self.assertEqual(listed["frame_op"], "list")

        switched = browser_pass2.prepare_frame_action(
            None, {"op": "switch", "selector": "iframe#editor"},
            BASE, STATE, tools)
        self.assertEqual(switched["kind"], "browser_control")
        self.assertIn("Frame selector", switched["detail"])
        self.assertEqual(tools.calls[-1], ("iframe#editor", "css"))

        by_index = browser_pass2.prepare_frame_action(
            None, {"op": "switch", "index": "2"}, BASE, STATE, tools)
        self.assertIn("index 2", by_index["summary"])

        parent = browser_pass2.prepare_frame_action(
            None, {"op": "parent"}, BASE, STATE, tools)
        self.assertEqual(parent["summary"], "Leave the current frame")
        main = browser_pass2.prepare_frame_action(
            None, {"op": "main"}, BASE, STATE, tools)
        self.assertEqual(main["summary"], "Return to the top page")

    def test_frame_preparation_rejects_non_frames(self):
        tools = FakeSelectorTools([{
            "tag": "div", "visible": True, "name": "Box",
        }])
        with self.assertRaises(ToolError):
            browser_pass2.prepare_frame_action(
                None, {"op": "switch", "selector": "div"}, BASE, STATE,
                tools)

    def test_dialog_preparation_and_validation(self):
        read = browser_pass2.prepare_dialog(
            None, {"op": "read"}, BASE, STATE)
        self.assertEqual(read["kind"], "browser_read")
        self.assertEqual(read["dialog_op"], "read")

        accepted = browser_pass2.prepare_dialog(
            None, {"op": "accept", "text": "Ada"}, BASE, STATE)
        self.assertEqual(accepted["kind"], "browser_write")
        self.assertIn("with text", accepted["summary"])

        dismissed = browser_pass2.prepare_dialog(
            None, {"op": "dismiss"}, BASE, STATE)
        self.assertEqual(dismissed["summary"], "Dismiss the page dialog")

        with self.assertRaises(ToolError):
            browser_pass2.prepare_dialog(None, {"op": "answer"}, BASE, STATE)

    def test_screenshot_preparation_validates_region_and_selector(self):
        tools = FakeSelectorTools([{
            "tag": "main", "visible": True, "name": "Content",
        }])
        with self.assertRaises(ToolError):
            browser_pass2.prepare_screenshot(
                None, {"region": "window"}, BASE, STATE, tools)

        prepared = browser_pass2.prepare_screenshot(
            None, {"region": "full", "selector": "main"},
            BASE, STATE, tools)
        self.assertEqual(prepared["kind"], "browser_read")
        self.assertIn("full page", prepared["summary"])
        self.assertIn("Element (CSS): main", prepared["detail"])

        visible = browser_pass2.prepare_screenshot(
            None, {"region": "visible"}, BASE, STATE, tools)
        self.assertIn("visible page", visible["summary"])

    def test_download_preparation(self):
        listed = browser_pass2.prepare_download(
            None, {}, BASE, STATE)
        self.assertEqual(listed["download_op"], "list")
        waited = browser_pass2.prepare_download(
            None, {"op": "wait"}, BASE, STATE)
        self.assertEqual(waited["summary"], "Wait for a browser download")
        with self.assertRaises(ToolError):
            browser_pass2.prepare_download(
                None, {"op": "cancel"}, BASE, STATE)

    def test_evaluate_preparation(self):
        with self.assertRaises(ToolError):
            browser_pass2.prepare_evaluate_action(
                None, {"op": "evaluate"}, BASE, STATE)
        with self.assertRaises(ToolError):
            browser_pass2.prepare_evaluate_action(
                None, {"op": "evaluate", "script": " "}, BASE, STATE)
        with self.assertRaises(ToolError):
            browser_pass2.prepare_evaluate_action(
                None, {"op": "evaluate",
                       "script": "return 1;",
                       "timeout": "soon"}, BASE, STATE)

        prepared = browser_pass2.prepare_evaluate_action(
            None, {"op": "evaluate", "script": "return 1 +\n1;",
                   "timeout": 5}, BASE, STATE)
        self.assertEqual(prepared["action"]["op"], "evaluate")
        self.assertEqual(prepared["action"]["timeout"], 5.0)
        self.assertIn("Script: return 1 +", prepared["detail"])
        self.assertIn("\\n", prepared["detail"])
        self.assertIn("Arbitrary page code", prepared["warning"])

        too_long = "x" * (browser_pass2.EVALUATE_SCRIPT_LIMIT + 1)
        with self.assertRaises(ToolError):
            browser_pass2.prepare_evaluate_action(
                None, {"op": "evaluate", "script": too_long}, BASE, STATE)

    def test_drag_preparation_uses_both_selectors(self):
        tools = FakeSelectorTools([{
            "tag": "li", "visible": True, "name": "Drop zone",
        }])
        match = {"tag": "li", "visible": True, "name": "Source"}
        prepared = browser_pass2.prepare_drag_action(
            None, {"selector": "li.source", "target_selector": "li.target"},
            BASE, STATE, tools, match)
        self.assertEqual(prepared["action"]["op"], "drag")
        self.assertEqual(prepared["action"]["target_selector"], "li.target")
        self.assertIn("Drag", prepared["summary"])

        with self.assertRaises(ToolError):
            browser_pass2.prepare_drag_action(
                None, {"selector": "li.source"}, BASE, STATE, tools, match)

    def test_selector_match_reports_missing_multiple_and_hidden(self):
        with self.assertRaises(ToolError):
            browser_pass2._selector_match(
                None, FakeSelectorTools([]), BASE, "div", "css", "target")
        with self.assertRaises(ToolError):
            browser_pass2._selector_match(
                None, FakeSelectorTools([{}, {}]), BASE, "div", "css",
                "target")
        with self.assertRaises(ToolError):
            browser_pass2._selector_match(
                None, FakeSelectorTools([{"visible": False}]), BASE, "div",
                "css", "target")
        with self.assertRaises(ToolError):
            browser_pass2._selector_match(
                None, FakeSelectorTools(), {"tab_id": "other"}, "div", "css",
                "target")

    def test_new_tool_results_keep_the_browser_anchor(self):
        class FakeBrowser(object):
            def frame_action(self, window, arguments, prepared):
                return {"frame_path": []}

            def handle_dialog(self, window, arguments, prepared):
                return {"open": False}

            def screenshot(self, window, arguments, prepared):
                return {"path": "/tmp/shot.png"}

            def list_downloads(self, window):
                return {"downloads": []}

        prepared = dict(BASE, arguments={}, tab_id="tab-1")
        with patch.object(browser_pass2, "_browser_module",
                          return_value=FakeBrowser()):
            with patch.object(browser_pass2, "_browser_result",
                              side_effect=lambda result, anchor: anchor):
                for execute, extra in (
                    (browser_pass2.execute_frame, {}),
                    (browser_pass2.execute_dialog, {}),
                    (browser_pass2.execute_screenshot, {}),
                    (browser_pass2.execute_download, {"download_op": "list"}),
                ):
                    self.assertEqual(
                        execute(None, dict(prepared, **extra)), "tab-1")


class BrowserPass2SpecTest(unittest.TestCase):
    def test_agent_specs_include_the_new_tools(self):
        specs = {spec["function"]["name"]: spec
                 for spec in tool_specs("agent")}
        self.assertIn("browser_read", specs)
        self.assertIn("run_command", specs)
        browser = specs["browser_read"]["function"]["parameters"]["properties"]
        for name in ("frames", "dialog", "screenshot", "downloads", "wait"):
            self.assertIn(name, browser["op"]["enum"])
        for name in ("selector", "selector_type", "condition", "state",
                     "timeout", "wait"):
            self.assertIn(name, browser)

    def test_agent_prompt_documents_the_new_tools(self):
        for phrase in ("browser_read", "op=frames", "op=dialog",
                       "op=screenshot", "op=downloads", "shadow_css",
                       "Execute_JavaScript", "actions\\execute"):
            self.assertIn(phrase, DEFAULT_AGENT_PROMPT)
        self.assertNotIn("Iframe content is not available yet",
                         DEFAULT_AGENT_PROMPT)

    def test_new_modules_are_small_and_present(self):
        for relative in (
            "isoxya/ai/browser/frame.py",
            "isoxya/ai/browser/dialog.py",
            "isoxya/ai/browser/downloads.py",
            "isoxya/ai/browser/screenshot.py",
            "isoxya/ai/agent/tools/browser_pass2.py",
        ):
            path = REPO_ROOT / relative
            self.assertTrue(path.is_file(), relative)
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertLess(len(lines), 700, relative)

    def test_browser_router_stays_small_and_routes_new_tools(self):
        path = REPO_ROOT / "isoxya/ai/agent/tools/registry.py"
        text = path.read_text(encoding="utf-8")
        self.assertIn('"browser_read"', text)
        self.assertIn("browser_read._prepare_browser_read", text)
        self.assertIn("browser_read._execute_browser_read", text)


@unittest.skipUnless(GTK_AVAILABLE, "GTK/WebKit is not importable here")
class BrowserPass2RuntimeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.actions = importlib.import_module(
            "isoxya.ai.browser.actions")
        cls.frame = importlib.import_module("isoxya.ai.browser.frame")
        cls.dialog = importlib.import_module("isoxya.ai.browser.dialog")
        cls.downloads = importlib.import_module(
            "isoxya.ai.browser.downloads")
        cls.screenshot = importlib.import_module(
            "isoxya.ai.browser.screenshot")
        cls.target = importlib.import_module("isoxya.ai.browser.target")

    def test_key_combinations_are_normalized(self):
        self.assertEqual(
            self.actions.parse_key_combo("Ctrl+Shift+Enter"),
            (["ctrl", "shift"], "Enter"))
        self.assertEqual(
            self.actions.parse_key_combo("Control+Alt+Delete"),
            (["ctrl", "alt"], "Delete"))
        self.assertEqual(
            self.actions.parse_key_combo("cmd+a"), (["meta"], "a"))
        self.assertEqual(
            self.actions.parse_key_combo("A"), ([], "A"))
        for value in ("", "Ctrl+", "Hyper+A"):
            with self.assertRaises(Exception):
                self.actions.parse_key_combo(value)
        key, code, name, modifiers = self.actions.key_info("Ctrl+Shift+A")
        self.assertEqual((key, code, name, modifiers),
                         ("A", 65, "KeyA", ["ctrl", "shift"]))
        self.assertEqual(self.actions.key_info("Enter"),
                         ("Enter", 13, "Enter", []))

    def test_modifier_steps_press_and_release(self):
        down = self.actions.modifier_steps(["ctrl", "alt"], down=True)
        up = self.actions.modifier_steps(["ctrl", "alt"], down=False)
        self.assertEqual([step["name"] for step in down], ["Control", "Alt"])
        self.assertTrue(all(step["down"] for step in down))
        self.assertFalse(any(step["down"] for step in up))
        self.assertEqual(self.actions.modifier_steps(["unknown"]), [])

    def test_frame_path_is_kept_per_view(self):
        view = SimpleNamespace()
        target = SimpleNamespace(view=view)
        self.assertEqual(self.target.frame_path(target), [])
        self.target.set_frame_path(target, [0, "editor", None])
        self.assertEqual(self.target.frame_path(target), [0, "editor"])
        self.target.reset_frame_path(target)
        self.assertEqual(self.target.frame_path(target), [])
        view._ws_ai_frame_path = "not-a-list"
        self.assertEqual(self.target.frame_path(target), [])

    def test_driver_frame_path_is_the_shared_source_of_truth(self):
        view = SimpleNamespace()
        driver = SimpleNamespace(_frame_path=[1, "frame"])
        window = SimpleNamespace(active_driver=driver)
        target = SimpleNamespace(view=view, window=window)
        self.assertEqual(self.target.frame_path(target), [1, "frame"])
        self.target.set_frame_path(target, [2])
        self.assertEqual(driver._frame_path, [2])
        self.assertEqual(view._ws_ai_frame_path, [2])

    def test_dialog_records_are_described(self):
        record = SimpleNamespace(
            dtype="PROMPT", message="Name?", default_text="Ada",
            answered=False)
        self.assertEqual(self.dialog.dialog_type(record), "prompt")
        self.assertEqual(self.dialog.describe_record(record), {
            "open": True,
            "type": "prompt",
            "message": "Name?",
            "default_text": "Ada",
            "answered": False,
        })
        self.assertEqual(self.dialog.describe_record(None), {"open": False})
        window = SimpleNamespace()
        self.assertEqual(self.dialog.handle_dialog(window, {"op": "read"}),
                         {"open": False})
        with self.assertRaises(Exception):
            self.dialog.handle_dialog(window, {"op": "answer"})

    def test_download_tracker_reports_finished_failed_and_timeout(self):
        finished = {
            "id": 7, "name": "report.csv", "path": "/tmp/report.csv",
            "url": "https://example.test/report.csv", "mime": "text/csv",
            "status": "finished", "error": None, "size": 12, "claimed": False,
        }
        tracker = self.downloads.AIDownloads(SimpleNamespace())
        tracker._ws_downloads = {
            "records": [finished], "sequence": 1, "sessions": {},
            "directory": None, "temporary": None,
        }
        result = tracker.wait(timeout=1)
        self.assertEqual(result["id"], 7)
        self.assertTrue(result["name"])
        self.assertTrue(finished["claimed"])

        failed = dict(finished, id=8, status="failed",
                      error="network stopped", claimed=False)
        tracker._ws_downloads["records"] = [failed]
        with self.assertRaises(Exception):
            tracker.wait(timeout=1)
        self.assertTrue(failed["claimed"])

        pending = dict(finished, id=9, status="pending", claimed=False)
        tracker._ws_downloads["records"] = [pending]
        with patch("isoxya.ai.browser.downloads.pump"):
            result = tracker.wait(timeout=0.01)
        self.assertTrue(result["timed_out"])
        self.assertEqual(result["downloads"][0]["id"], 9)

    def test_screenshot_paths_are_sequential(self):
        with tempfile.TemporaryDirectory() as directory:
            window = SimpleNamespace(_ws_ai_screenshot_dir=directory)
            first = self.screenshot._next_path(window)
            second = self.screenshot._next_path(window)
            self.assertEqual(os.path.dirname(first), directory)
            self.assertEqual(os.path.basename(first), "screenshot-001.png")
            self.assertEqual(os.path.basename(second), "screenshot-002.png")
            self.assertTrue(os.path.isdir(directory))


if __name__ == "__main__":
    unittest.main()
