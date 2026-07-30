# -*- coding: utf-8 -*-
"""Live WebKit checks for B3 shadow DOM and same-origin frames."""

import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from webstudio.actions.registry import new_action
from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.actions.runtime.interpreter import execute_actions
from webstudio.browser.compat import (
    By, NoSuchElementException, NoSuchFrameException,
)


class _Handler(BaseHTTPRequestHandler):
    pages = {}
    requests = []
    requests_lock = threading.Lock()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        with self.requests_lock:
            self.requests.append(path)
        body = self.pages.get(path)
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        payload = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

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
class BuiltinBrowserB3LiveTest(unittest.TestCase):
    top_template = """<!doctype html><html><head><meta charset="utf-8"></head><body>
        <input id="top-input">
        <div id="shadow-host"></div>
        <div id="closed-host"></div>
        <iframe id="frame-a" name="alpha" src="/frame-a"></iframe>
        <iframe id="frame-b" name="beta" src="/frame-b"></iframe>
        <iframe id="cross" name="cross" src="http://127.0.0.1:%d/cross"></iframe>
        <script>
          class NestedWidget extends HTMLElement {
            connectedCallback() {
              if (this.shadowRoot) return;
              const root = this.attachShadow({mode: "open"});
              root.innerHTML = '<input id="deep-input">';
            }
          }
          class ShadowWidget extends HTMLElement {
            connectedCallback() {
              if (this.shadowRoot) return;
              const root = this.attachShadow({mode: "open"});
              root.innerHTML =
                '<input id="shadow-input">' +
                '<button id="shadow-button"><span>Shadow Action</span></button>' +
                '<span id="shadow-result"></span><nested-widget></nested-widget>';
              root.querySelector("#shadow-button").addEventListener(
                "click", function() {
                  root.querySelector("#shadow-result").textContent = "clicked";
                });
            }
          }
          class ClosedWidget extends HTMLElement {
            connectedCallback() {
              if (this._closedRoot) return;
              this._closedRoot = this.attachShadow({mode: "closed"});
              this._closedRoot.innerHTML = '<input id="closed-input">';
            }
          }
          customElements.define("nested-widget", NestedWidget);
          customElements.define("shadow-widget", ShadowWidget);
          customElements.define("closed-widget", ClosedWidget);
          const host = document.getElementById("shadow-host");
          host.appendChild(document.createElement("shadow-widget"));
          document.getElementById("closed-host").appendChild(
            document.createElement("closed-widget"));
        </script>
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

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.server_thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        cls.port = cls.server.server_address[1]

        cls.cross_server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.cross_thread = threading.Thread(
            target=cls.cross_server.serve_forever, daemon=True)
        cls.cross_thread.start()
        cls.cross_port = cls.cross_server.server_address[1]

        _Handler.pages = {
            "/frame-a": """<!doctype html><html><body>
                <input id="frame-input">
                <iframe id="nested-frame" name="nested" src="/nested"></iframe>
              </body></html>""",
            "/frame-b": """<!doctype html><html><body>
                <input id="frame-input">
              </body></html>""",
            "/nested": """<!doctype html><html><body>
                <input id="nested-input">
              </body></html>""",
            "/cross": """<!doctype html><html><body>
                <input id="cross-input">
              </body></html>""",
        }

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
        cls.top_html = cls.top_template % cls.cross_port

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
            for server in (cls.server, cls.cross_server):
                server.shutdown()
                server.server_close()

    def setUp(self):
        with _Handler.requests_lock:
            _Handler.requests = []
        self.driver.switch_to.default_content()
        type(self).loaded = False
        self.view.stop_loading()
        self.view.load_html(self.top_html, "http://127.0.0.1:%d/" % self.port)
        self.wait_for(self.page_ready, 5)
        self.wait_for(self.frames_ready, 5)

    def page_ready(self):
        if not type(self).loaded:
            return False
        try:
            return self.driver.execute_script(
                "return document.readyState") == "complete"
        except Exception:
            return False

    def frames_ready(self):
        try:
            return self.driver.execute_script(
                "var a = document.querySelector('#frame-a');"
                "var b = document.querySelector('#frame-b');"
                "function ready(f) {"
                "  try {"
                "    var d = f.contentDocument;"
                "    if (!d || d.readyState !== 'complete') return false;"
                "    if (!d.querySelector('#frame-input')) return false;"
                "    var n = d.querySelector('#nested-frame');"
                "    return !n || (n.contentDocument &&"
                "                  n.contentDocument.readyState === 'complete');"
                "  } catch (e) { return false; }"
                "}"
                "return ready(a) && ready(b);")
        except Exception:
            return False

    def wait_for(self, predicate, timeout=5):
        deadline = time.monotonic() + timeout
        while not predicate():
            if time.monotonic() >= deadline:
                self.fail("timed out waiting for the page")
            self.driver.pump_main(0.01)

    def wait_for_request(self, path, timeout=5):
        def seen():
            with _Handler.requests_lock:
                return path in _Handler.requests

        self.wait_for(seen, timeout)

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

    def test_shadow_css_searches_open_roots_recursively(self):
        self.assertEqual(
            self.driver.find_elements(By.CSS_SELECTOR, "#shadow-input"), [])
        shadow_input = self.driver.find_element("shadow css", "#shadow-input")
        shadow_input.send_keys("Ada")
        self.assertEqual(shadow_input.get_attribute("value"), "Ada")

        deep = self.driver.find_element("shadow css", "#deep-input")
        deep.send_keys("Nested")
        self.assertEqual(deep.get_attribute("value"), "Nested")

        self.assertEqual(
            self.driver.find_elements("shadow css", "#closed-input"), [])
        with self.assertRaises(NoSuchElementException) as caught:
            self.driver.find_element("shadow css", "#closed-input")
        self.assertIn("closed shadow roots", str(caught.exception))

    def test_shadow_text_clicks_a_button_inside_a_component(self):
        matches = self.driver.find_elements("shadow text", "Shadow Action")
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].tag_name, "span")
        self.assertEqual(
            self.driver.find_elements("shadow text", "Shadow"), [])

        variables = self.run_actions([
            self.make("Press_Element", locator_strategy="Shadow Text",
                      locator_value="Shadow Action"),
            self.make(
                "Execute_JavaScript",
                code="return document.querySelector('shadow-widget')"
                     ".shadowRoot.querySelector('#shadow-result').textContent;",
                save_to="shadow_result"),
        ])
        self.assertEqual(variables["shadow_result"], "clicked")

    def test_frame_by_index_and_parent_returns_to_top_level_content(self):
        variables = self.run_actions([
            self.make("Switch_to_Frame", frame="0"),
            self.make("Type_Text", locator_strategy="CSS Selector",
                      locator_value="#frame-input", text="Index"),
            self.make("Switch_to_Parent_Frame"),
            self.make("Type_Text", locator_strategy="CSS Selector",
                      locator_value="#top-input", text="Top"),
            self.make(
                "Execute_JavaScript",
                code="return {top: document.querySelector('#top-input').value,"
                     " frame: document.querySelector('#frame-a')"
                     ".contentDocument.querySelector('#frame-input').value};",
                save_to="content"),
        ])
        self.assertEqual(variables["content"], {"top": "Top", "frame": "Index"})

    def test_name_and_nested_frames_return_one_level_at_a_time(self):
        variables = self.run_actions([
            self.make("Switch_to_Frame", frame="alpha"),
            self.make("Switch_to_Frame", frame="nested"),
            self.make("Type_Text", locator_strategy="CSS Selector",
                      locator_value="#nested-input", text="Deep"),
            self.make("Switch_to_Parent_Frame"),
            self.make("Type_Text", locator_strategy="CSS Selector",
                      locator_value="#frame-input", text="Parent"),
            self.make("Switch_to_Parent_Frame"),
            self.make(
                "Execute_JavaScript",
                code="var a = document.querySelector('#frame-a');"
                     "var n = a.contentDocument.querySelector('#nested-frame');"
                     "return {parent: a.contentDocument"
                     ".querySelector('#frame-input').value,"
                     " nested: n.contentDocument"
                     ".querySelector('#nested-input').value};",
                save_to="content"),
        ])
        self.assertEqual(
            variables["content"], {"parent": "Parent", "nested": "Deep"})

    def test_switch_to_frame_by_id(self):
        variables = self.run_actions([
            self.make("Switch_to_Frame", frame="frame-b"),
            self.make("Type_Text", locator_strategy="CSS Selector",
                      locator_value="#frame-input", text="By ID"),
            self.make("Switch_to_Parent_Frame"),
            self.make(
                "Execute_JavaScript",
                code="return document.querySelector('#frame-b')"
                     ".contentDocument.querySelector('#frame-input').value;",
                save_to="frame_value"),
        ])
        self.assertEqual(variables["frame_value"], "By ID")

    def test_switch_to_frame_by_element_target(self):
        frame = self.driver.find_element(By.CSS_SELECTOR, "#frame-b")
        self.driver.switch_to.frame(frame)
        self.assertEqual(
            self.driver.execute_script(
                "return document.querySelector('#frame-input') !== null;"),
            True)
        self.driver.switch_to.default_content()
        self.assertEqual(
            self.driver.execute_script(
                "return document.querySelector('#top-input') !== null;"),
            True)

    def test_cross_origin_frame_fails_clearly_without_changing_context(self):
        self.wait_for_request("/cross")
        with self.assertRaises(NoSuchFrameException) as caught:
            self.driver.switch_to.frame("cross")
        self.assertIn("cross-origin", str(caught.exception))
        self.assertEqual(self.driver._frame_path, [])
        self.assertEqual(
            self.driver.execute_script(
                "return document.querySelector('#top-input') !== null;"),
            True)

        with self.assertRaises(ActionError) as action_error:
            self.run_actions([
                self.make("Switch_to_Frame", frame="cross"),
            ])
        self.assertEqual(action_error.exception.code, "no_such_frame")
        self.assertIn("cross-origin", str(action_error.exception))


if __name__ == "__main__":
    unittest.main()
