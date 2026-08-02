# -*- coding: utf-8 -*-
"""B2: JavaScript results, async scripts, waits, and shared locators."""

import queue
import unittest
from pathlib import Path

from webstudio.actions.registry import new_action
from webstudio.actions.runtime.browser import (
    wait_for_condition, wait_for_network_idle,
)
from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.actions.runtime.interpreter import execute_actions
from webstudio.browser.compat import By
from webstudio.browser.locators import locator_for, missing_element_message
from webstudio.browser.ui.frame_scripts import NETWORK_IDLE_SCRIPT


class FakeWindow:
    def __init__(self):
        self.webdriver_config = {"wait_timeout": 7}
        self.default_webdriver_config = {"max_loop_iterations": 1000}
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False
        self._last_notified_vars = None

    def check_pause_and_stop(self):
        return self.stop_requested


class FakeDriver:
    def __init__(self):
        self.calls = []
        self.script_results = []
        self.script_timeout = None
        self.network_idle_args = None

    def execute_script(self, code):
        self.calls.append(("script", code))
        if self.script_results:
            return self.script_results.pop(0)
        return None

    def execute_async_script(self, code, timeout=None):
        self.calls.append(("async", code, timeout))
        return {"ok": True}

    def set_script_timeout(self, seconds):
        self.script_timeout = seconds

    def pump_main(self, seconds):
        self.calls.append(("pump", seconds))

    def wait_for_network_idle(self, timeout, idle_time):
        self.network_idle_args = (timeout, idle_time)
        return True


class BrowserB2ActionTest(unittest.TestCase):
    def setUp(self):
        self.window = FakeWindow()
        self.driver = FakeDriver()
        self.window.active_driver = self.driver
        self.variables = {}

    def run_actions(self, actions):
        execute_actions(self.window, actions, self.variables, self.driver)

    def make(self, name, **settings):
        action = new_action(name)
        action.update(settings)
        return action

    def test_sync_javascript_result_is_saved(self):
        self.driver.script_results = [{"price": 42, "items": [1, 2]}]
        self.run_actions([
            self.make("Execute_JavaScript",
                      code="return {price: 42, items: [1, 2]};",
                      save_to="page_data"),
        ])
        self.assertEqual(
            self.variables["page_data"], {"price": 42, "items": [1, 2]})
        self.assertEqual(self.driver.calls[0][0], "script")

    def test_sync_javascript_result_can_be_discarded(self):
        self.driver.script_results = ["ignored"]
        self.run_actions([
            self.make("Execute_JavaScript", code="return 'ignored';"),
        ])
        self.assertNotIn("page_data", self.variables)

    def test_async_javascript_uses_the_project_timeout_and_saves(self):
        self.run_actions([
            self.make("Execute_Async_JavaScript",
                      code="return await Promise.resolve({ok: true});",
                      save_to="async_result"),
        ])
        self.assertEqual(self.variables["async_result"], {"ok": True})
        self.assertEqual(self.driver.script_timeout, 7)
        self.assertEqual(
            self.driver.calls[0],
            ("async", "return await Promise.resolve({ok: true});", 7))

    def test_wait_for_condition_polls_and_stores_the_truthy_result(self):
        self.driver.script_results = [False, 0, "ready"]
        self.run_actions([
            self.make("Wait_for_Condition",
                      condition="return window.ready;",
                      interval="0.01", timeout="2", save_to="state"),
        ])
        self.assertEqual(self.variables["state"], "ready")
        scripts = [call for call in self.driver.calls if call[0] == "script"]
        self.assertEqual(len(scripts), 3)

    def test_wait_for_condition_timeout_is_an_action_error(self):
        self.driver.script_results = [False, False]
        with self.assertRaises(ActionError) as caught:
            self.run_actions([
                self.make("Wait_for_Condition",
                          condition="return false;", interval="0.01",
                          timeout="0"),
            ])
        self.assertEqual(caught.exception.code, "timeout")

    def test_wait_for_condition_requires_code(self):
        with self.assertRaises(ValueError):
            wait_for_condition(self.driver, "  ", timeout=1)

    def test_wait_for_network_idle_passes_the_action_settings(self):
        self.run_actions([
            self.make("Wait_for_Network_Idle", timeout="4", idle_time="0.2"),
        ])
        self.assertEqual(self.driver.network_idle_args, (4.0, 0.2))

    def test_network_idle_fallback_waits_for_ready_state(self):
        class NoTrackerDriver:
            def __init__(self):
                self.pumps = 0

            def execute_script(self, code):
                self.pumps += 1
                return "complete" if self.pumps > 1 else "loading"

            def pump_main(self, seconds):
                pass

        driver = NoTrackerDriver()
        self.assertTrue(wait_for_network_idle(driver, timeout=1, idle_time=0))
        self.assertGreaterEqual(driver.pumps, 2)


class LocatorMappingTest(unittest.TestCase):
    def test_action_names_use_the_shared_mapping(self):
        self.assertEqual(locator_for("CSS Selector", ".item"),
                         (By.CSS_SELECTOR, ".item"))
        self.assertEqual(locator_for("Partial Link Text", "Next"),
                         (By.PARTIAL_LINK_TEXT, "Next"))
        self.assertEqual(locator_for("Shadow CSS", ".item"),
                         ("shadow css", ".item"))
        self.assertEqual(locator_for("Shadow Text", "Save"),
                         ("shadow text", "Save"))
        self.assertEqual(locator_for("Unknown", "//x"), (By.XPATH, "//x"))

    def test_shadow_lookup_errors_mention_closed_roots(self):
        self.assertIn("closed shadow roots",
                      missing_element_message("shadow css", "#x"))
        self.assertIn("closed shadow roots",
                      missing_element_message("shadow text", "Save"))
        self.assertNotIn("closed shadow roots",
                         missing_element_message(By.CSS_SELECTOR, "#x"))

    def test_network_tracker_is_injected_at_document_start(self):
        self.assertIn("__wsNetworkIdle", NETWORK_IDLE_SCRIPT)
        self.assertIn("originalFetch", NETWORK_IDLE_SCRIPT)
        self.assertIn("XMLHttpRequest", NETWORK_IDLE_SCRIPT)
        source = (Path(__file__).resolve().parents[1] /
                  "webstudio" / "browser" / "ui" / "tabs.py").read_text(
                      encoding="utf-8")
        self.assertIn("NETWORK_IDLE_SCRIPT", source)
        self.assertIn("UserScriptInjectionTime.START", source)


if __name__ == "__main__":
    unittest.main()
