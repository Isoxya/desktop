# -*- coding: utf-8 -*-
"""Live WebKit checks for the B5 locator tester; gated by WEBSTUDIO_GTK_TESTS."""

import os
import time
import unittest
from types import SimpleNamespace

from webstudio.actions.spec import Param, ParamType
from webstudio.browser.locator_probe import LocatorProbeError, probe_locator


@unittest.skipUnless(
    os.environ.get("WEBSTUDIO_GTK_TESTS") == "1",
    "set WEBSTUDIO_GTK_TESTS=1 where GTK 4 and WebKit 6 are installed",
)
class BuiltinBrowserB5LiveTest(unittest.TestCase):
    HTML = """<!doctype html><html><body>
        <div id="buy">Buy now</div>
        <div class="item">One</div>
        <div class="item">Two</div>
        <div id="hidden" style="display:none">Hidden</div>
      </body></html>"""

    @classmethod
    def setUpClass(cls):
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            gi.require_version("WebKit", "6.0")
            from gi.repository import Adw, Gtk, WebKit
            Gtk.init()
        except Exception as exc:  # pragma: no cover - environment gated
            raise unittest.SkipTest("GTK/WebKit is not available: %s" % exc)

        from webstudio.browser.builtin.driver import BuiltinBrowserDriver

        cls.gtk_window = Gtk.Window()
        cls.gtk_window.set_default_size(800, 600)
        cls.gtk_window.set_opacity(0.0)
        cls.tab_view = Adw.TabView()
        cls.view = WebKit.WebView()
        cls.tab_view.append(cls.view)
        cls.gtk_window.set_child(cls.tab_view)
        cls.gtk_window.present()

        cls.window = _LiveWindow(cls.tab_view)
        cls.driver = BuiltinBrowserDriver(cls.window)
        cls.driver.startup()
        cls.loaded = False
        cls.view.connect("load-changed", cls._on_load)

    @classmethod
    def _on_load(cls, _view, event):
        from gi.repository import WebKit
        if event == WebKit.LoadEvent.FINISHED:
            cls.loaded = True

    @classmethod
    def tearDownClass(cls):
        try:
            cls.driver.quit()
        finally:
            try:
                cls.gtk_window.set_visible(False)
                cls.gtk_window.destroy()
            except Exception:
                pass

    def setUp(self):
        type(self).loaded = False
        self.view.stop_loading()
        self.view.load_html(self.HTML, None)
        self.wait_for(self.page_ready, 5)
        self.window.active_driver = None

    def page_ready(self):
        if not type(self).loaded:
            return False
        try:
            return self.driver.execute_script(
                "return document.readyState") == "complete"
        except Exception:
            return False

    def wait_for(self, predicate, timeout=5):
        deadline = time.monotonic() + timeout
        while not predicate():
            if time.monotonic() >= deadline:
                self.fail("timed out waiting for the page")
            self.driver.pump_main(0.01)

    def test_raw_view_probe_reports_count_text_and_visibility(self):
        result = probe_locator(self.window, "CSS Selector", "#buy")
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["text"], "Buy now")
        self.assertTrue(result["visible"])

        hidden = probe_locator(self.window, "CSS Selector", "#hidden")
        self.assertEqual(hidden["count"], 1)
        self.assertFalse(hidden["visible"])

        many = probe_locator(self.window, "CSS Selector", ".item")
        self.assertEqual(many["count"], 2)
        self.assertEqual(many["text"], "One")

    def test_raw_view_probe_does_not_mutate_or_navigate(self):
        before = self.driver.execute_script(
            "return document.body.innerHTML")
        uri = self.view.get_uri()
        probe_locator(self.window, "CSS Selector", ".item")
        self.assertEqual(
            self.driver.execute_script("return document.body.innerHTML"),
            before)
        self.assertEqual(self.view.get_uri(), uri)

    def test_raw_view_probe_preserves_backend_selector_errors(self):
        with self.assertRaises(LocatorProbeError) as raised:
            probe_locator(self.window, "CSS Selector", "##")
        self.assertIn("InvalidSelectorException", str(raised.exception))
        self.assertIn("Invalid CSS selector", str(raised.exception))

    def test_probe_uses_an_active_driver_when_present(self):
        self.window.active_driver = self.driver
        result = probe_locator(self.window, "CSS Selector", ".item")
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["text"], "One")
        self.assertTrue(result["visible"])

    def test_locator_editor_test_button_shows_the_result(self):
        from webstudio.actions.ui.dialog_views import LocatorTextView

        param = Param(
            "locator_value", "Locator Value", ParamType.TEXT)
        dialog = SimpleNamespace(
            parent_window=self.window,
            views={"locator_strategy": SimpleNamespace(
                get=lambda: "CSS Selector")},
        )
        view = LocatorTextView(dialog, param, "#buy")
        self.assertEqual(view.test_button.get_label(), "Test")
        view._test_locator(None)
        self.assertTrue(view.status_row.get_visible())
        self.assertEqual(view.status_row.get_title(), "1 match")
        self.assertIn("Buy now", view.status_row.get_subtitle())
        self.assertIn("Visible", view.status_row.get_subtitle())


class _LiveWindow:
    def __init__(self, tab_view):
        import queue
        self.browser_tab_view = tab_view
        self.stop_requested = False
        self.is_running = True
        self.detached_browser_window = None
        self.overlay_split_view = None
        self._ws_eval_view = None
        self._ws_dialog_broker = None
        self.ui_queue = queue.Queue()
        self._last_notified_vars = None
        self.active_driver = None
        self.active_process = None
        self.state_file_path = None

    def check_pause_and_stop(self):
        return self.stop_requested


if __name__ == "__main__":
    unittest.main()
