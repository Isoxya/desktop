# -*- coding: utf-8 -*-
"""AI browser tools over the WebView2 host without WebKitGTK."""

import os
import tempfile
import unittest
from types import SimpleNamespace

from webstudio.browser.ai.bridge import evaluate
from webstudio.browser.ai.dialog import WebView2AIDialogBroker, broker_for
from webstudio.browser.ai.downloads import AIDownloads


class _FakeView:
    IS_WEBVIEW2 = True

    def __init__(self):
        self.calls = []

    def evaluate_javascript(self, script, timeout=None):
        self.calls.append((script, timeout))
        return {"ok": {"answer": 42}}


class _FakeSubscription:
    def __init__(self, event_name):
        self.event_name = event_name
        self.closed = False

    def close(self):
        self.closed = True


class _FakeCDP:
    def __init__(self):
        self.calls = []
        self.subscriptions = []

    def call(self, method, params=None, timeout=None):
        self.calls.append((method, params or {}))
        return {}

    def subscribe(self, event_name, callback, timeout=None):
        subscription = _FakeSubscription(event_name)
        self.subscriptions.append(subscription)
        return subscription


class WebView2AIBridgeTest(unittest.TestCase):
    def test_evaluate_uses_the_synchronous_webview2_host(self):
        view = _FakeView()
        self.assertEqual(evaluate(view, "return 1;", timeout=4), {"answer": 42})
        self.assertEqual(len(view.calls), 1)
        self.assertEqual(view.calls[0][1], 4.0)


class WebView2AIDialogTest(unittest.TestCase):
    def test_webview2_views_get_the_cdp_dialog_broker(self):
        view = SimpleNamespace(IS_WEBVIEW2=True)
        window = SimpleNamespace()
        broker = broker_for(window, view)
        self.assertIsInstance(broker, WebView2AIDialogBroker)
        self.assertIs(broker_for(window, view), broker)
        self.assertEqual(broker.open_record(), None)

    def test_hook_subscribes_and_tracks_a_dialog(self):
        view = SimpleNamespace(IS_WEBVIEW2=True)
        view.cdp = _FakeCDP()
        broker = WebView2AIDialogBroker(SimpleNamespace())
        broker.hook(view)
        methods = [method for method, _params in view.cdp.calls]
        self.assertIn("Page.enable", methods)
        self.assertEqual(
            [subscription.event_name
             for subscription in view.cdp.subscriptions],
            ["Page.javascriptDialogOpening", "Page.javascriptDialogClosed"])
        broker.opened(view, {"type": "alert", "message": "Hello"})
        record = broker.open_record()
        self.assertIsNotNone(record)
        self.assertEqual(record.message, "Hello")
        broker.resolve(record, accept=True)
        self.assertIn(
            ("Page.handleJavaScriptDialog", {"accept": True}),
            view.cdp.calls)

    def test_hook_replaces_subscriptions_when_the_controller_changes(self):
        view = SimpleNamespace(IS_WEBVIEW2=True)
        first = _FakeCDP()
        view.cdp = first
        broker = WebView2AIDialogBroker(SimpleNamespace())
        broker.hook(view)
        self.assertEqual(len(first.subscriptions), 2)

        second = _FakeCDP()
        view.cdp = second
        broker.hook(view)
        self.assertTrue(all(subscription.closed
                            for subscription in first.subscriptions))
        self.assertEqual(len(second.subscriptions), 2)


class WebView2AIDownloadTest(unittest.TestCase):
    def test_tracking_uses_cdp_download_events(self):
        view = _FakeView()
        view.cdp = _FakeCDP()
        window = SimpleNamespace()
        tracker = AIDownloads(window)
        tracker.track(view)
        methods = [method for method, _params in view.cdp.calls]
        self.assertIn("Browser.setDownloadBehavior", methods)
        self.assertEqual(tracker.list(), [])
        result = tracker.wait(timeout=0.01)
        self.assertTrue(result["timed_out"])

    def test_tracking_reconfigures_after_the_controller_changes(self):
        view = _FakeView()
        first = _FakeCDP()
        view.cdp = first
        tracker = AIDownloads(SimpleNamespace())
        tracker.track(view)
        self.assertEqual(len(first.subscriptions), 4)

        second = _FakeCDP()
        view.cdp = second
        tracker.track(view)
        self.assertTrue(all(subscription.closed
                            for subscription in first.subscriptions))
        self.assertIn("Browser.setDownloadBehavior", [
            method for method, _params in second.calls])
        self.assertEqual(len(second.subscriptions), 4)


class WebView2AIScreenshotTest(unittest.TestCase):
    def test_webview2_screenshot_uses_the_host_capture(self):
        from webstudio.browser.ai.screenshot import screenshot

        class FakePage:
            def get_title(self):
                return "Example"

        class FakeHost:
            IS_WEBVIEW2 = True
            _ws_profile_name = "Default"
            _ws_ai_tab_id = "tab-1"

            def __init__(self):
                self.captured = None

            def get_title(self):
                return "Example"

            def get_uri(self):
                return "https://example.test/"

            def is_loading(self):
                return False

            def evaluate_javascript(self, script, timeout=None):
                return {"ok": {}} if "scrollIntoView" in script else {"ok": {}}

            def capture_screenshot(self, path, full=False):
                self.captured = (path, full)
                with open(path, "wb") as handle:
                    handle.write(
                        b"\x89PNG\r\n\x1a\n"
                        b"\x00\x00\x00\rIHDR"
                        b"\x00\x00\x00\x02\x00\x00\x00\x03"
                        b"\x08\x06\x00\x00\x00"
                        b"\x00\x00\x00\x00")
                return {"path": path, "width": 2, "height": 3,
                        "region": "full" if full else "visible"}

        page = FakePage()
        host = FakeHost()
        tab_view = SimpleNamespace(
            get_selected_page=lambda: page,
            get_n_pages=lambda: 1,
            get_nth_page=lambda _index: page,
        )
        page.get_child = lambda: host
        with tempfile.TemporaryDirectory() as directory:
            window = SimpleNamespace(
                browser_tab_view=tab_view,
                _ws_ai_screenshot_dir=directory,
            )
            result = screenshot(window, {"region": "full"})
            self.assertTrue(result["path"].startswith(directory + os.sep))
            self.assertEqual(result["width"], 2)
            self.assertEqual(result["height"], 3)
            self.assertEqual(result["region"], "full")
            self.assertTrue(os.path.isfile(result["path"]))
            self.assertEqual(host.captured[1], True)


if __name__ == "__main__":
    unittest.main()
