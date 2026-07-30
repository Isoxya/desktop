# -*- coding: utf-8 -*-
"""Live WebKit checks for B2; run with WEBSTUDIO_GTK_TESTS=1."""

import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from webstudio.actions.registry import new_action
from webstudio.actions.runtime.interpreter import execute_actions
from webstudio.browser.compat import (
    By, JavascriptException, TimeoutException,
)


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        time.sleep(0.35 if "slow" in self.path else 0.01)
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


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

    def check_pause_and_stop(self):
        return self.stop_requested


@unittest.skipUnless(
    os.environ.get("WEBSTUDIO_GTK_TESTS") == "1",
    "set WEBSTUDIO_GTK_TESTS=1 where GTK 4 and WebKit 6 are installed",
)
class BuiltinBrowserB2LiveTest(unittest.TestCase):
    HTML = """<!doctype html><html><body>
        <input id="name">
        <input id="agree" type="checkbox">
        <select id="country">
          <option value="us">United States</option>
          <option value="ca">Canada</option>
        </select>
        <div id="ready">ready</div>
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
        from webstudio.browser.ui.frame_scripts import NETWORK_IDLE_SCRIPT

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.server_thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        cls.port = cls.server.server_address[1]

        cls.gtk_window = Gtk.Window()
        cls.gtk_window.set_default_size(800, 600)
        # Keep the test page laid out for visibility checks without showing a
        # window over the developer's desktop.
        cls.gtk_window.set_opacity(0.0)
        cls.tab_view = Adw.TabView()
        cls.view = WebKit.WebView()
        cls.tab_view.append(cls.view)
        cls.gtk_window.set_child(cls.tab_view)
        cls.gtk_window.present()

        content_manager = cls.view.get_user_content_manager()
        content_manager.add_script(WebKit.UserScript.new(
            NETWORK_IDLE_SCRIPT,
            WebKit.UserContentInjectedFrames.ALL_FRAMES,
            WebKit.UserScriptInjectionTime.START,
            None, None))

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
            cls.server.shutdown()
            cls.server.server_close()

    def setUp(self):
        type(self).loaded = False
        self.view.stop_loading()
        self.view.load_html(self.HTML, None)
        self.wait_for(self.page_ready, 5)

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

    def run_actions(self, actions):
        self.window.stop_requested = False
        self.window.active_driver = self.driver
        variables = {}
        execute_actions(self.window, actions, variables, self.driver)
        return variables

    def make(self, name, **settings):
        action = new_action(name)
        action.update(settings)
        return action

    def test_sync_results_keep_element_references(self):
        from webstudio.browser.builtin.element import BuiltinElement
        result = self.driver.execute_script(
            "return {n: 2 + 3, el: document.querySelector('#name')};")
        self.assertEqual(result["n"], 5)
        self.assertIsInstance(result["el"], BuiltinElement)
        self.assertEqual(result["el"].get_attribute("id"), "name")

    def test_sync_javascript_errors_fail_the_script(self):
        with self.assertRaises(JavascriptException):
            self.driver.execute_script("throw new Error('boom');")

    def test_async_promise_callback_rejection_and_timeout(self):
        self.assertEqual(
            self.driver.execute_async_script(
                "return await new Promise(r => setTimeout(() => r({n: 5}), 30));",
                timeout=2),
            {"n": 5})
        self.assertEqual(
            self.driver.execute_async_script(
                "var done = arguments[arguments.length - 1];"
                "setTimeout(function() { done('ok'); }, 30);",
                timeout=2),
            "ok")
        with self.assertRaises(JavascriptException):
            self.driver.execute_async_script(
                "throw new Error('async boom');", timeout=2)
        with self.assertRaises(TimeoutException):
            self.driver.execute_async_script(
                "return await new Promise(function() {});", timeout=0.25)
        # Cancellation must leave the tab usable for the next action.
        self.assertEqual(self.driver.execute_script("return 4 + 1;"), 5)

    def test_network_idle_waits_for_fetch_and_xhr(self):
        self.driver.execute_script(
            "fetch('http://127.0.0.1:%d/slow?fetch=1')"
            ".then(function(r) { return r.text(); });" % self.port)
        state = self.driver._network_idle_state(2)
        self.assertGreaterEqual(state["pending"], 1)
        started = time.monotonic()
        self.assertTrue(self.driver.wait_for_network_idle(
            timeout=3, idle_time=0.1))
        self.assertGreaterEqual(time.monotonic() - started, 0.2)

        self.driver.execute_script(
            "var x = new XMLHttpRequest();"
            "x.open('GET', 'http://127.0.0.1:%d/slow?xhr=1');"
            "x.send();" % self.port)
        state = self.driver._network_idle_state(2)
        self.assertGreaterEqual(state["pending"], 1)
        self.assertTrue(self.driver.wait_for_network_idle(
            timeout=3, idle_time=0.1))

    def test_form_actions_work_on_local_html(self):
        variables = self.run_actions([
            self.make("Type_Text", locator_strategy="CSS Selector",
                      locator_value="#name", text="Ada"),
            self.make("Check_Box", locator_strategy="CSS Selector",
                      locator_value="#agree"),
            self.make("Select_Dropdown_Option",
                      locator_strategy="CSS Selector",
                      locator_value="#country", option="Canada"),
            self.make(
                "Execute_JavaScript",
                code="return {name: document.querySelector('#name').value,"
                     " agree: document.querySelector('#agree').checked,"
                     " country: document.querySelector('#country').value};",
                save_to="form"),
        ])
        self.assertEqual(
            variables["form"],
            {"name": "Ada", "agree": True, "country": "ca"})


if __name__ == "__main__":
    unittest.main()
