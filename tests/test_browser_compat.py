# -*- coding: utf-8 -*-
"""Browser helpers stay independent of Selenium; GTK tests are gated."""

import os
import unittest

from tests.support import (
    PACKAGE_ROOT, imports_prefix, module_level_imports, python_files,
    relative_path,
)
from webstudio.browser import compat


class _Element:
    tag_name = "select"

    def __init__(self, text="", value="", selected=False):
        self.text = text
        self.value = value
        self.selected = selected
        self.clicked = False

    def find_elements(self, by, value):
        return self._options

    def is_selected(self):
        return self.selected

    def get_attribute(self, name):
        return self.value if name == "value" else None

    def click(self):
        self.clicked = True


class _Driver:
    def __init__(self):
        self.pumps = []
        self.calls = []

    def pump_main(self, seconds):
        self.pumps.append(seconds)

    def find_element(self, by, value):
        raise compat.NoSuchElementException()

    def double_click(self, element):
        self.calls.append(("double_click", element))

    def context_click(self, element):
        self.calls.append(("context_click", element))

    def move_to(self, element):
        self.calls.append(("move_to", element))

    def drag_and_drop(self, source, target):
        self.calls.append(("drag_and_drop", source, target))


class BrowserCompatTest(unittest.TestCase):
    def test_compat_imports_do_not_pull_in_gtk_or_selenium(self):
        names = module_level_imports(PACKAGE_ROOT / "browser" / "compat.py")
        self.assertFalse(imports_prefix(names, "gi"))
        self.assertFalse(imports_prefix(names, "selenium"))

    def test_action_modules_do_not_import_selenium(self):
        violations = []
        for path in python_files():
            relative = relative_path(path)
            if not (relative.startswith("webstudio/actions/web/")
                    or relative == "webstudio/actions/runtime/browser.py"):
                continue
            names = module_level_imports(path)
            if imports_prefix(names, "selenium"):
                violations.append(relative)
        self.assertEqual(violations, [])

    def test_wait_pumps_the_driver_main_loop_and_ignores_missing_elements(self):
        driver = _Driver()
        wait = compat.WebDriverWait(driver, 0.05, poll_frequency=0.001)

        class NoSuchElementException(Exception):
            pass

        state = {"calls": 0}

        def condition(_driver):
            state["calls"] += 1
            if state["calls"] < 3:
                raise NoSuchElementException()
            return True

        self.assertTrue(wait.until(condition))
        self.assertGreaterEqual(len(driver.pumps), 2)

    def test_wait_timeout_is_a_compat_error(self):
        driver = _Driver()
        with self.assertRaises(compat.TimeoutException):
            compat.WebDriverWait(
                driver, 0.01, poll_frequency=0.001
            ).until(lambda _driver: False)

    def test_wait_stops_when_the_window_requests_it(self):
        driver = _Driver()
        driver.window = type("Window", (), {"stop_requested": True})()
        with self.assertRaises(compat.TimeoutException):
            compat.WebDriverWait(
                driver, 1, poll_frequency=0.001
            ).until(lambda _driver: False)

    def test_action_chains_use_builtin_methods(self):
        driver = _Driver()
        source, target = object(), object()
        compat.ActionChains(driver).double_click(source).perform()
        compat.ActionChains(driver).context_click(source).perform()
        compat.ActionChains(driver).move_to_element(source).perform()
        compat.ActionChains(driver).drag_and_drop(source, target).perform()
        self.assertEqual(driver.calls, [
            ("double_click", source),
            ("context_click", source),
            ("move_to", source),
            ("drag_and_drop", source, target),
        ])

    def test_select_matches_visible_text_and_value(self):
        select = _Element()
        by_text = _Element(text="United States", value="US")
        by_value = _Element(text="Other", value="CA")
        select._options = [by_text, by_value]
        compat.Select(select).select_by_visible_text("United  States")
        self.assertTrue(by_text.clicked)
        compat.Select(select).select_by_value("CA")
        self.assertTrue(by_value.clicked)


@unittest.skipUnless(
    os.environ.get("WEBSTUDIO_GTK_TESTS") == "1",
    "set WEBSTUDIO_GTK_TESTS=1 where GTK 4 and WebKit 6 are installed",
)
class BuiltinMainLoopReliabilityTest(unittest.TestCase):
    def _driver(self):
        from webstudio.browser.builtin.mainloop import BuiltinMainLoopMixin

        class Window:
            stop_requested = False

        return BuiltinMainLoopMixin(Window())

    def test_element_from_another_tab_is_stale(self):
        driver = self._driver()
        driver._current_handle = "tab-a"
        with self.assertRaises(compat.StaleElementReferenceException):
            driver._js_on("tab-b", "return {ok: true};")

    def test_stop_interrupts_a_pumping_operation(self):
        driver = self._driver()
        driver.window.stop_requested = True
        with self.assertRaises(compat.TimeoutException):
            driver._pump({}, ("done",), 10, "a test operation")

    def test_stop_rejects_interruptible_submit_before_it_runs(self):
        driver = self._driver()
        driver.window.stop_requested = True
        called = []
        with self.assertRaises(compat.TimeoutException):
            driver._submit(lambda: called.append(True), "a test job")
        self.assertEqual(called, [])

    def test_noninterruptible_submit_still_closes_after_stop(self):
        driver = self._driver()
        driver.window.stop_requested = True
        self.assertTrue(driver._submit(
            lambda: True, "close browser session", interruptible=False))


if __name__ == "__main__":
    unittest.main()
