# -*- coding: utf-8 -*-
"""Live WebKit checks for recorder/eyedropper persistence across documents."""

import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from webstudio.browser.ui import frame_scripts


class _Handler(BaseHTTPRequestHandler):
    PAGE = b"""<!doctype html><html><body>
        <div id="box" style="width:200px;height:100px">target</div>
        <img src="/slow.png" alt="">
      </body></html>"""

    def do_GET(self):
        if self.path == "/slow.png":
            time.sleep(2.0)
            body = b"x"
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(self.PAGE)))
        self.end_headers()
        self.wfile.write(self.PAGE)

    def log_message(self, *args):
        pass


@unittest.skipUnless(
    os.environ.get("WEBSTUDIO_GTK_TESTS") == "1",
    "set WEBSTUDIO_GTK_TESTS=1 where GTK 4 and WebKit 6 are installed",
)
class RecorderPersistenceLiveTest(unittest.TestCase):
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

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.server_thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        cls.url = "http://127.0.0.1:%d/" % cls.server.server_address[1]

        cls.gtk_window = Gtk.Window()
        cls.gtk_window.set_default_size(800, 600)
        cls.gtk_window.set_opacity(0.0)
        cls.tab_view = Adw.TabView()
        cls.view = WebKit.WebView()
        cls.tab_view.append(cls.view)
        cls.gtk_window.set_child(cls.tab_view)
        cls.gtk_window.present()

        content_manager = cls.view.get_user_content_manager()
        content_manager.add_script(WebKit.UserScript.new(
            frame_scripts.FRAME_SCRIPT,
            WebKit.UserContentInjectedFrames.ALL_FRAMES,
            WebKit.UserScriptInjectionTime.END,
            None,
            None,
        ))
        cls.committed = False
        cls.finished = False
        cls.view.connect("load-changed", cls._on_load)

    @classmethod
    def _on_load(cls, view, event):
        from gi.repository import WebKit

        if event == WebKit.LoadEvent.COMMITTED:
            cls.committed = True
            cls._apply_mode(view)
        elif event == WebKit.LoadEvent.FINISHED:
            cls.finished = True
            cls._apply_mode(view)

    @classmethod
    def _apply_mode(cls, view):
        view.evaluate_javascript(
            frame_scripts.apply_mode_js(True, True),
            -1, None, None, None, None, None)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.gtk_window.set_visible(False)
            cls.gtk_window.destroy()
        finally:
            cls.server.shutdown()
            cls.server.server_close()

    def setUp(self):
        type(self).committed = False
        type(self).finished = False
        self.view.stop_loading()

    def _pump_until(self, predicate, timeout=8):
        deadline = time.monotonic() + timeout
        while not predicate():
            if time.monotonic() >= deadline:
                self.fail("timed out waiting for the page")
            from gi.repository import GLib
            GLib.MainContext.default().iteration(False)

    def _eval(self, script, timeout=5):
        result = {}

        def done(view, job):
            try:
                value = view.evaluate_javascript_finish(job)
                result["value"] = value.to_string()
            except Exception as exc:  # pragma: no cover - diagnostic only
                result["error"] = str(exc)

        self.view.evaluate_javascript(
            script, -1, None, None, None, done)

        def ready():
            return "value" in result or "error" in result

        self._pump_until(ready, timeout)
        self.assertNotIn("error", result)
        return result["value"]

    def test_capture_mode_is_armed_before_load_finishes(self):
        self.view.load_uri(self.url)
        self._pump_until(lambda: self.committed)
        self.assertFalse(self.finished, "slow resource should still be loading")
        state = self._eval(
            "JSON.stringify({recorder: !!window.__recorderActive, "
            "eyedropper: !!window.__eyedropperEnabled, "
            "ready: document.readyState})")
        self.assertIn('"recorder":true', state)
        self.assertIn('"eyedropper":true', state)
        self._pump_until(lambda: self.finished)
        self.assertEqual(
            self._eval("document.readyState"), "complete")

    def test_capture_mode_survives_reload_before_load_finishes(self):
        self.view.load_uri(self.url)
        self._pump_until(lambda: self.finished)
        type(self).committed = False
        type(self).finished = False
        self.view.reload()
        self._pump_until(lambda: self.committed)
        self.assertFalse(self.finished, "reload should still be in flight")
        self.assertEqual(
            self._eval("String(!!window.__recorderActive)"), "true")
        self._pump_until(lambda: self.finished)

    def test_eyedropper_rehighlight_at_last_pointer_position(self):
        self.view.load_uri(self.url)
        self._pump_until(lambda: self.finished)
        result = self._eval("""
            (function() {
                var box = document.getElementById('box');
                var rect = box.getBoundingClientRect();
                document.dispatchEvent(new MouseEvent('mousemove', {
                    clientX: rect.left + rect.width / 2,
                    clientY: rect.top + rect.height / 2,
                    bubbles: true
                }));
                window.__webstudioApplyMode({
                    recorder: false, eyedropper: false, method: 'XPath'
                });
                window.__webstudioApplyMode({
                    recorder: false, eyedropper: true, method: 'XPath'
                });
                return box.classList.contains('webstudio-highlight');
            })()
        """)
        self.assertEqual(result, "true")


if __name__ == "__main__":
    unittest.main()
