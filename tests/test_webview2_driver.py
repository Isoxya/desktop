# -*- coding: utf-8 -*-
"""WebView2 action driver tests with a fake host and CDP transport.

These tests exercise the request shapes the driver sends to WebView2 and the
backend-neutral element/script layer it borrows from the built-in WebKitGTK
driver.  They do not need a Windows machine or a real WebView2 controller.
"""

import base64
import os
import tempfile
import unittest

from webstudio.browser.builtin.element import BuiltinElement
from webstudio.browser.compat import (
    JavascriptException, LoadFailureException, UnsupportedFeatureException,
)
from webstudio.browser.webview2.driver import WebView2BrowserDriver


class FakeSubscription:
    def __init__(self, event_name, callback):
        self.event_name = event_name
        self.callback = callback
        self.closed = False

    def close(self):
        self.closed = True


class FakeCDP:
    def __init__(self, router=None):
        self.calls = []
        self.subscriptions = []
        self.router = router
        self.default_result = {}

    def call(self, method, params=None, timeout=None, cancel_event=None):
        params = params or {}
        self.calls.append((method, params, timeout))
        if self.router is not None:
            return self.router(method, params)
        return self.default_result

    def subscribe(self, event_name, callback, timeout=None):
        subscription = FakeSubscription(event_name, callback)
        self.subscriptions.append(subscription)
        return subscription

    def methods(self):
        return [method for method, _params, _timeout in self.calls]

    def params_for(self, method):
        return [params for name, params, _timeout in self.calls
                if name == method]


class FakeHost:
    IS_WEBVIEW2 = True

    def __init__(self, cdp, uri="https://example.test/page"):
        self.cdp = cdp
        self.uri = uri
        self.title = "Example"
        self.loading = False
        self.load_events = 0
        self.load_polls = 0
        self.navigated = []
        self.back_count = 0
        self.forward_count = 0
        self.reload_count = 0
        self._ws_driver_prepared = True
        self._ws_driver_error = None

    def load_uri(self, uri):
        self.uri = str(uri)
        self.navigated.append(self.uri)
        self.loading = False
        self.load_events += 1

    def get_load_state(self):
        self.load_polls += 1
        return {
            "loading": self.loading,
            "events": self.load_events + self.load_polls,
            "last": None,
            "uri": self.uri,
            "title": self.title,
        }

    def is_loading(self):
        return bool(self.loading)

    def get_uri(self):
        return self.uri

    def get_title(self):
        return self.title

    def can_go_back(self):
        return True

    def can_go_forward(self):
        return True

    def go_back(self):
        self.back_count += 1

    def go_forward(self):
        self.forward_count += 1

    def reload(self):
        self.reload_count += 1


class FakePage:
    def __init__(self, child):
        self._child = child

    def get_child(self):
        return self._child


class FakeTabView:
    def __init__(self, pages):
        self.pages = list(pages)
        self.selected = self.pages[0] if self.pages else None

    def get_n_pages(self):
        return len(self.pages)

    def get_nth_page(self, index):
        return self.pages[index]

    def get_selected_page(self):
        return self.selected

    def set_selected_page(self, page):
        self.selected = page

    def close_page(self, page):
        if page in self.pages:
            self.pages.remove(page)


class FakeWindow:
    def __init__(self, tab_view):
        self.browser_tab_view = tab_view
        self.detached_browser_window = None
        self.overlay_split_view = None
        self.stop_requested = False
        self.is_running = False

    def create_browser_tab(self, uri="about:blank", select=True,
                           profile_name=None):
        host = FakeHost(FakeCDP(), uri=uri)
        page = FakePage(host)
        self.browser_tab_view.pages.append(page)
        if select:
            self.browser_tab_view.selected = page
        return page


class WebView2DriverTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cdp = FakeCDP()
        self.host = FakeHost(self.cdp)
        self.page = FakePage(self.host)
        self.tab_view = FakeTabView([self.page])
        self.window = FakeWindow(self.tab_view)
        self.driver = WebView2BrowserDriver(self.window)
        self.addCleanup(self._close_driver)

    def _close_driver(self):
        broker = getattr(self.driver, "_dialog_broker", None)
        if broker is not None:
            broker.resolve_all()
        downloads = getattr(self.driver, "_downloads", None)
        if downloads is not None:
            self.driver._cleanup_download_files()

    def _runtime_router(self, handler):
        def route(method, params):
            if method == "Runtime.evaluate":
                return handler(params.get("expression") or "", params)
            return {}
        self.cdp.router = route

    # -- navigation -------------------------------------------------------- #
    def test_navigation_and_document_properties(self):
        self._runtime_router(
            lambda expression, _params: {
                "result": {"value": {"ok": "<html>source</html>"}}})
        self.driver.get("https://example.test/next")
        self.assertEqual(self.host.navigated, ["https://example.test/next"])
        self.assertEqual(self.driver.current_url, "https://example.test/next")
        self.assertEqual(self.driver.title, "Example")
        self.assertEqual(self.driver.page_source, "<html>source</html>")

        self.driver.back()
        self.driver.forward()
        self.driver.refresh()
        self.assertEqual(self.host.back_count, 1)
        self.assertEqual(self.host.forward_count, 1)
        self.assertEqual(self.host.reload_count, 1)

    def test_invalid_url_is_rejected_before_navigation(self):
        with self.assertRaises(LoadFailureException):
            self.driver.get("example.test")
        self.assertEqual(self.host.navigated, [])

    def test_async_script_uses_an_async_iife_for_cdp(self):
        self._runtime_router(
            lambda _expression, _params: {
                "result": {"value": {"ok": "done"}}})
        value = self.driver.execute_async_script(
            "var done = arguments[arguments.length - 1]; done('done');")
        self.assertEqual(value, "done")
        expression = self.cdp.params_for("Runtime.evaluate")[-1]["expression"]
        self.assertTrue(expression.startswith("(async function()"))
        self.assertIn("await __user.apply", expression)

    # -- elements ---------------------------------------------------------- #
    def test_element_lookup_text_click_and_typing(self):
        def route(expression, _params):
            if "var list = wsAll(" in expression:
                return {"result": {"value": {"ok": [
                    {"__e": 7, "__d": "doc-1"},
                ]}}}
            if "return {ok: wsEnc(wsText(el))}" in expression:
                return {"result": {"value": {"ok": "Hello"}}}
            return {"result": {"value": {"ok": True}}}
        self._runtime_router(route)

        element = self.driver.find_element("css selector", "#go")
        self.assertIsInstance(element, BuiltinElement)
        self.assertEqual(element.text, "Hello")
        element.click()
        element.send_keys("a", "\ue007", "b")

        expressions = [
            params.get("expression", "")
            for method, params, _timeout in self.cdp.calls
            if method == "Runtime.evaluate"
        ]
        self.assertTrue(any("wsAll(" in expression for expression in expressions))
        self.assertTrue(any("wsMouse(" in expression for expression in expressions))
        self.assertTrue(any("wsPerform(" in expression for expression in expressions))
        self.assertTrue(any('"op": "mod"' in expression for expression in expressions))

    def test_execute_script_materializes_element_tokens(self):
        self._runtime_router(
            lambda expression, _params: {
                "result": {"value": {"ok": {"__e": 9, "__d": "doc-1"}}}})
        value = self.driver.execute_script("return document.body")
        self.assertIsInstance(value, BuiltinElement)
        self.assertEqual(value._id, 9)

    def test_frames_change_the_frame_path(self):
        self._runtime_router(
            lambda _expression, _params: {
                "result": {"value": {"ok": True}}})
        self.driver.switch_to.frame(0)
        self.assertEqual(self.driver._frame_path, [0])
        self.driver.switch_to.parent_frame()
        self.assertEqual(self.driver._frame_path, [])
        self.driver.switch_to.frame("named")
        self.assertEqual(self.driver._frame_path, ["named"])
        self.driver.switch_to.default_content()
        self.assertEqual(self.driver._frame_path, [])
        self.assertTrue(any(
            "wsCtx(" in params.get("expression", "")
            for method, params, _timeout in self.cdp.calls
            if method == "Runtime.evaluate"))

    def test_network_idle_uses_the_injected_page_counter(self):
        self._runtime_router(
            lambda _expression, _params: {
                "result": {"value": {"ok": {
                    "pending": 0, "events": 4, "ready": "complete"}}}})
        self.assertTrue(self.driver.wait_for_network_idle(
            timeout=1.0, idle_time=0.0))

    # -- dialogs ----------------------------------------------------------- #
    def test_alerts_are_held_and_answered_through_cdp(self):
        broker = self.driver._broker()
        broker.opened(self.host, {"type": "alert", "message": "Are you sure?"})
        alert = self.driver.switch_to.alert
        self.assertEqual(alert.text, "Are you sure?")
        alert.accept()
        self.assertIn(
            {"accept": True},
            self.cdp.params_for("Page.handleJavaScriptDialog"))

    def test_prompt_accepts_typed_text_and_beforeunload_never_blocks(self):
        broker = self.driver._broker()
        broker.opened(self.host, {
            "type": "prompt", "message": "Name?", "defaultPrompt": "guest"})
        alert = self.driver.switch_to.alert
        alert.send_keys("Ada")
        alert.accept()
        self.assertIn(
            {"accept": True, "promptText": "Ada"},
            self.cdp.params_for("Page.handleJavaScriptDialog"))

        self.cdp.calls.clear()
        broker.opened(self.host, {
            "type": "beforeunload", "message": "Leave?"})
        self.assertIn(
            {"accept": True},
            self.cdp.params_for("Page.handleJavaScriptDialog"))

    # -- cookies ----------------------------------------------------------- #
    def test_cookies_merge_the_session_store_and_round_trip(self):
        def route(method, _params):
            if method == "Network.getCookies":
                return {"cookies": [{
                    "name": "a", "value": "1", "domain": "example.test",
                    "path": "/", "secure": True, "httpOnly": True,
                    "sameSite": "Lax", "expires": 123.5,
                }]}
            if method == "Network.getAllCookies":
                return {"cookies": [
                    {"name": "a", "value": "1", "domain": "example.test",
                     "path": "/", "secure": True, "httpOnly": True},
                    {"name": "b", "value": "2", "domain": ".example.test",
                     "path": "/"},
                    {"name": "other", "value": "3", "domain": "other.test",
                     "path": "/"},
                ]}
            if method == "Network.setCookie":
                return {"success": True}
            return {}
        self.cdp.router = route

        cookies = self.driver.get_cookies()
        self.assertEqual([cookie["name"] for cookie in cookies], ["a", "b"])
        self.assertEqual(cookies[0]["expiry"], 123)
        self.assertTrue(cookies[0]["secure"])
        self.assertTrue(cookies[0]["httpOnly"])

        self.assertTrue(self.driver.add_cookie({
            "name": "c", "value": "3", "sameSite": "lax", "expiry": 9,
        }))
        params = self.cdp.params_for("Network.setCookie")[-1]
        self.assertEqual(params["name"], "c")
        self.assertEqual(params["sameSite"], "Lax")
        self.assertEqual(params["expires"], 9.0)
        self.assertEqual(params["url"], "https://example.test/page")

        self.assertTrue(self.driver.delete_cookie("b"))
        self.assertTrue(any(
            params.get("name") == "b"
            for params in self.cdp.params_for("Network.deleteCookies")))
        self.assertTrue(self.driver.delete_all_cookies())
        self.assertIn("Network.clearBrowserCookies", self.cdp.methods())

    def test_cookie_requires_a_normal_page(self):
        self.host.uri = "about:blank"
        with self.assertRaises(Exception):
            self.driver.add_cookie({"name": "a", "value": "1"})

    # -- screenshots ------------------------------------------------------- #
    def test_page_and_element_screenshots_write_png_files(self):
        def route(method, params):
            if method == "Runtime.evaluate":
                expression = params.get("expression") or ""
                if "var r = el.getBoundingClientRect" in expression:
                    return {"result": {"value": {"ok": {
                        "x": 10, "y": 20, "width": 30, "height": 40}}}}
                if "window.scrollX" in expression:
                    return {"result": {"value": {"ok": {"x": 5, "y": 6}}}}
                return {"result": {"value": {"ok": True}}}
            if method == "Page.captureScreenshot":
                return {"data": base64.b64encode(b"png-bytes").decode("ascii")}
            return {}
        self.cdp.router = route

        page_path = os.path.join(self.tmp.name, "nested", "page.png")
        self.assertTrue(self.driver.save_screenshot(page_path))
        with open(page_path, "rb") as handle:
            self.assertEqual(handle.read(), b"png-bytes")

        element = BuiltinElement(self.driver, self.driver._current_handle, {
            "__e": 1, "__d": "doc-1"})
        element_path = os.path.join(self.tmp.name, "element.png")
        self.assertTrue(self.driver.save_element_screenshot(element, element_path))
        params = self.cdp.params_for("Page.captureScreenshot")[-1]
        self.assertEqual(params["clip"]["x"], 15.0)
        self.assertEqual(params["clip"]["y"], 26.0)
        self.assertEqual(params["clip"]["width"], 30.0)
        self.assertEqual(params["clip"]["height"], 40.0)

    def test_full_page_screenshot_uses_layout_metrics(self):
        def route(method, _params):
            if method == "Page.getLayoutMetrics":
                return {"cssContentSize": {"width": 800, "height": 1200}}
            if method == "Page.captureScreenshot":
                return {"data": base64.b64encode(b"full").decode("ascii")}
            return {}
        self.cdp.router = route
        path = os.path.join(self.tmp.name, "full.png")
        self.assertTrue(self.driver.save_screenshot(path, region="full"))
        params = self.cdp.params_for("Page.captureScreenshot")[-1]
        self.assertTrue(params["captureBeyondViewport"])
        self.assertEqual(params["clip"]["width"], 800.0)
        self.assertEqual(params["clip"]["height"], 1200.0)

    # -- uploads ----------------------------------------------------------- #
    def test_upload_sets_and_verifies_a_file_input(self):
        path = os.path.join(self.tmp.name, "upload.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("payload")

        def route(expression, _params):
            if "el.files" in expression:
                return {"result": {"value": {"ok": 1}}}
            if "return wsGet(" in expression:
                return {"result": {"objectId": "object-1"}}
            return {"result": {"value": {"ok": True}}}
        self._runtime_router(route)
        element = BuiltinElement(self.driver, self.driver._current_handle, {
            "__e": 2, "__d": "doc-1"})

        self.assertTrue(self.driver.upload_file(element, path))
        params = self.cdp.params_for("DOM.setFileInputFiles")[-1]
        self.assertEqual(params["files"], [os.path.realpath(path)])
        self.assertEqual(params["objectId"], "object-1")
        self.assertIn("Runtime.releaseObject", self.cdp.methods())

    # -- downloads --------------------------------------------------------- #
    def test_downloads_are_tracked_saved_and_consumed(self):
        def route(method, _params):
            if method in ("Browser.setDownloadBehavior",
                          "Page.setDownloadBehavior"):
                return {}
            return {}
        self.cdp.router = route
        self.driver._sync_views_main()
        directory = os.path.join(self.tmp.name, "downloads")
        self.driver.set_download_directory(directory)
        self.assertIn("Browser.setDownloadBehavior", self.cdp.methods())
        self.assertTrue(any(
            subscription.event_name == "Browser.downloadWillBegin"
            for subscription in self.cdp.subscriptions))

        self.driver._on_download_event(
            self.host, "Browser.downloadWillBegin", {
                "guid": "g1",
                "suggestedFilename": "report.txt",
                "url": "https://example.test/report.txt",
            })
        record = self.driver.downloads()[0]
        self.assertEqual(record["status"], "pending")
        with open(record["path"], "wb") as handle:
            handle.write(b"report")
        self.driver._on_download_event(
            self.host, "Browser.downloadProgress", {
                "guid": "g1", "state": "completed", "receivedBytes": 6,
            })
        record = self.driver.downloads()[0]
        self.assertEqual(record["status"], "finished")
        self.assertEqual(record["size"], 6)

        target = os.path.join(self.tmp.name, "saved", "report.txt")
        self.assertEqual(self.driver.save_download(record, target), target)
        self.assertTrue(os.path.isfile(target))
        self.assertTrue(self.driver.wait_for_download(0.1)["id"])
        self.driver.consume_download(record["id"])
        self.assertEqual(self.driver.downloads(), [])

    def test_cancelled_download_is_reported_as_failed(self):
        self.driver._on_download_event(
            self.host, "Browser.downloadWillBegin", {
                "guid": "g2", "suggestedFilename": "cancelled.bin"})
        self.driver._on_download_event(
            self.host, "Browser.downloadProgress", {
                "guid": "g2", "state": "canceled"})
        self.assertEqual(self.driver.downloads()[0]["status"], "failed")

    # -- failures ---------------------------------------------------------- #
    def test_existing_host_is_reprepared_after_controller_replacement(self):
        self.host._ws_driver_prepared = False
        self.cdp.calls.clear()
        self.driver._sync_views_main()
        self.assertTrue(self.host._ws_driver_prepared)
        self.assertIn("Page.enable", self.cdp.methods())
        self.assertTrue(any(
            subscription.event_name == "Page.javascriptDialogOpening"
            for subscription in self.cdp.subscriptions))

    def test_missing_cdp_client_is_an_unsupported_feature(self):
        self.host.cdp = None
        with self.assertRaises(UnsupportedFeatureException):
            self.driver._eval(self.host, "1")

    def test_bridge_dispatches_named_script_messages(self):
        from webstudio.browser.webview2.bridge import (
            BRIDGE_SCRIPT, WebView2ScriptBridge,
        )

        received = []
        bridge = WebView2ScriptBridge(None)
        bridge.set_handler(
            "recorderHandler", lambda payload: received.append(payload))
        payload = '{"name":"recorderHandler","payload":"{\\"type\\":\\"click\\"}"}'
        bridge.on_binding_called({
            "name": "__wsNative",
            "payload": payload,
        })
        self.assertEqual(received, ['{"type":"click"}'])
        self.assertIn("recorderHandler", BRIDGE_SCRIPT)
        self.assertIn("xpathHandler", BRIDGE_SCRIPT)

    def test_bridge_installs_the_binding_before_page_scripts(self):
        from webstudio.browser.webview2.bridge import WebView2ScriptBridge

        class FakeBridgeCDP:
            def __init__(self):
                self.calls = []
                self.subscriptions = []

            def call(self, method, params=None, timeout=None):
                self.calls.append((method, params or {}))
                return {}

            def subscribe(self, event_name, callback, timeout=None):
                subscription = FakeSubscription(event_name, callback)
                self.subscriptions.append(subscription)
                return subscription

        cdp = FakeBridgeCDP()
        bridge = WebView2ScriptBridge(None)
        bridge.install(cdp)
        methods = [method for method, _params in cdp.calls]
        self.assertEqual(methods[0], "Page.enable")
        self.assertIn("Runtime.addBinding", methods)
        self.assertEqual(cdp.subscriptions[0].event_name,
                         "Runtime.bindingCalled")
        scripts = [
            params.get("source") or params.get("expression")
            for method, params in cdp.calls
            if method in ("Page.addScriptToEvaluateOnNewDocument",
                          "Runtime.evaluate")
        ]
        self.assertTrue(scripts)
        self.assertIn("__wsNativeBridge", scripts[0])
        self.assertTrue(any("__wsNetworkIdle" in script for script in scripts))
        bridge.close()
        self.assertTrue(cdp.subscriptions[0].closed)

    def test_cdp_command_errors_become_javascript_errors(self):
        def route(_method, _params):
            raise RuntimeError("transport exploded")
        self.cdp.router = route
        with self.assertRaises(JavascriptException):
            self.driver._eval(self.host, "1")


if __name__ == "__main__":
    unittest.main()
