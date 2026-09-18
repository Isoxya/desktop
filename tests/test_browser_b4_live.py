# -*- coding: utf-8 -*-
"""Live WebKit checks for B4 file uploads; run with WEBSTUDIO_GTK_TESTS=1."""

import os
import threading
import time
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from webstudio.actions.registry import new_action
from webstudio.actions.runtime.interpreter import execute_actions
from webstudio.actions.runtime.vfs import cleanup_run
from webstudio.variables import FileValue


class _Handler(BaseHTTPRequestHandler):
    pages = {}

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/download":
            payload = b"download payload\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header(
                "Content-Disposition", 'attachment; filename="report.txt"')
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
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
        self.state_file_path = None

    def check_pause_and_stop(self):
        return self.stop_requested


@unittest.skipUnless(
    os.environ.get("WEBSTUDIO_GTK_TESTS") == "1",
    "set WEBSTUDIO_GTK_TESTS=1 where GTK 4 and WebKit 6 are installed",
)
class BuiltinBrowserB4LiveTest(unittest.TestCase):
    HTML = """<!doctype html><html><body>
        <input id="file" type="file">
        <input id="hidden-file" type="file" style="display:none">
        <div id="result"></div>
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

        _Handler.pages = {
            "/downloads": """<!doctype html><html><body>
                <a id="download" href="/download">Download report</a>
              </body></html>""",
            "/cookies": """<!doctype html><html><body>
                <div id="cookie-page">Cookie page</div>
              </body></html>""",
            "/screenshot": """<!doctype html><html><body
                style="margin:0;padding:0">
                <div style="height:400px"></div>
                <div id="box" style="width:120px;height:80px;background:#2a7"></div>
                <div style="height:2200px"></div>
              </body></html>""",
        }
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.server_thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        cls.port = cls.server.server_address[1]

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

    def run_upload(self, run_id, locator_value):
        variables = {
            "file": FileValue.from_text("upload.txt", "upload payload"),
        }
        action = new_action("Upload_File")
        action.update(locator_strategy="CSS Selector",
                      locator_value=locator_value, file="@file")
        self.window.stop_requested = False
        self.window.active_driver = self.driver
        try:
            execute_actions(
                self.window, [action], variables, self.driver, run_id=run_id)
        finally:
            cleanup_run(run_id)
        return variables

    def selected_file(self, selector):
        return self.driver.execute_script(
            "var f = document.querySelector(%r).files[0];"
            "return f ? {name: f.name, size: f.size, type: f.type} : null;"
            % selector)

    def test_upload_sets_the_file_without_a_picker(self):
        run_id = "b4-live-%s" % uuid.uuid4().hex
        self.run_upload(run_id, "#file")
        self.assertEqual(
            self.selected_file("#file"),
            {"name": "upload.txt", "size": 14, "type": "text/plain"})

    def test_upload_sets_a_hidden_file_input(self):
        run_id = "b4-live-%s" % uuid.uuid4().hex
        self.run_upload(run_id, "#hidden-file")
        self.assertEqual(
            self.selected_file("#hidden-file"),
            {"name": "upload.txt", "size": 14, "type": "text/plain"})

    def load_url(self, path):
        type(self).loaded = False
        self.view.stop_loading()
        self.view.load_uri("http://127.0.0.1:%d%s" % (self.port, path))
        self.wait_for(self.page_ready, 5)

    def run_actions(self, actions, variables, run_id):
        self.window.stop_requested = False
        self.window.active_driver = self.driver
        execute_actions(
            self.window, actions, variables, self.driver, run_id=run_id,
            track_recovery=True)

    def png_size(self, data):
        from gi.repository import GdkPixbuf, Gio, GLib
        stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data))
        pixbuf = GdkPixbuf.Pixbuf.new_from_stream(stream, None)
        return pixbuf.get_width(), pixbuf.get_height()

    def test_click_starts_a_download_that_can_be_waited_saved_and_reported(self):
        run_id = "b4-download-%s" % uuid.uuid4().hex
        self.load_url("/downloads")
        click = new_action("Press_Element")
        click.update(locator_strategy="CSS Selector",
                     locator_value="#download")
        wait = new_action("Wait_for_Download")
        wait.update(timeout="10", save_to="downloaded_file")
        variables = {}
        try:
            self.run_actions([click, wait], variables, run_id)
            downloaded = variables["downloaded_file"]
            self.assertIsInstance(downloaded, FileValue)
            self.assertEqual(downloaded.name, "report.txt")
            self.assertEqual(downloaded.read_bytes(), b"download payload\n")
            self.assertEqual(self.driver.downloads(), [])

            save = new_action("Save_Download")
            save.update(source="@downloaded_file", path="saved/renamed.txt")
            self.run_actions([save], variables, run_id)
            renamed = variables["downloaded_file"]
            self.assertIsInstance(renamed, FileValue)
            self.assertEqual(renamed.name, "renamed.txt")
            self.assertEqual(renamed.read_bytes(), b"download payload\n")
            self.assertEqual(renamed.blob_id, downloaded.blob_id)
        finally:
            cleanup_run(run_id)

    def test_cookie_flags_survive_add_read_and_delete(self):
        self.load_url("/cookies")
        expiry = int(time.time()) + 3600
        self.driver.add_cookie({
            "name": "b4_cookie", "value": "yes", "path": "/",
            "secure": True, "httpOnly": True, "sameSite": "Lax",
            "expiry": expiry,
        })
        cookie = self.driver.get_cookie("b4_cookie")
        self.assertIsNotNone(cookie)
        self.assertEqual(cookie["value"], "yes")
        self.assertTrue(cookie["secure"])
        self.assertTrue(cookie["httpOnly"])
        self.assertEqual(cookie["sameSite"], "Lax")
        self.assertGreaterEqual(cookie["expiry"], expiry - 5)
        self.driver.delete_cookie("b4_cookie")
        self.assertIsNone(self.driver.get_cookie("b4_cookie"))

        self.driver.add_cookie({"name": "one", "value": "1", "path": "/"})
        self.driver.add_cookie({"name": "two", "value": "2", "path": "/"})
        self.driver.delete_all_cookies()
        self.assertEqual(self.driver.get_cookies(), [])

    def test_visible_full_page_and_element_screenshots_go_through_vfs(self):
        run_id = "b4-shot-%s" % uuid.uuid4().hex
        self.load_url("/screenshot")
        variables = {}
        try:
            for region, target, path in (
                    ("Visible Viewport", "", "shots/visible.png"),
                    ("Full Page", "", "shots/full.png"),
                    ("Element", "#box", "shots/element.png")):
                action = new_action("Take_Screenshot")
                action.update(region=region, target=target,
                              target_by="CSS Selector", path=path)
                self.run_actions([action], variables, run_id)
                value = variables["screenshot"]
                self.assertIsInstance(value, FileValue)
                self.assertEqual(value.name, os.path.basename(path))
                width, height = self.png_size(value.read_bytes())
                self.assertGreater(width, 0)
                self.assertGreater(height, 0)
                if region == "Full Page":
                    self.assertGreater(height, 1000)
                if region == "Element":
                    scale = float(self.view.get_scale_factor() or 1)
                    self.assertAlmostEqual(width, 120 * scale, delta=4)
                    self.assertAlmostEqual(height, 80 * scale, delta=4)
            self.assertEqual(variables["screenshot"].name, "element.png")
        finally:
            cleanup_run(run_id)


if __name__ == "__main__":
    unittest.main()
