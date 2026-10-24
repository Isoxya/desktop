# -*- coding: utf-8 -*-
"""Downloads triggered by AI browser actions."""

import time

from webstudio.browser.ai.bridge import pump
from webstudio.browser.ai.common import BrowserToolError
from webstudio.browser.builtin.downloads import BuiltinDownloadMixin
from webstudio.browser.compat import TimeoutException
from webstudio.browser.chromium.downloads import WebView2DownloadMixin


class _WebView2DownloadAdapter(WebView2DownloadMixin):
    """Expose one WebView2 host through the download mixin's API."""

    def __init__(self, window, host):
        self.window = window
        self.host = host
        self._views = {id(host): host}
        self._downloads = None

    def _cdp(self, host):
        return host.cdp

    def pump_main(self, seconds=0.1):
        pump(seconds)

    def track(self):
        self._configure_download_host(self.host)


class AIDownloads(BuiltinDownloadMixin):
    """Track downloads for the visible tab using the built-in staging logic.

    The browser driver owns downloads while an automation runs.  The AI uses
    the same staging directory and filename rules without starting a driver.
    """

    def __init__(self, window):
        self.window = window
        self._views = {}
        self._webview2 = {}

    def track(self, view):
        self._views[id(view)] = view
        if getattr(view, "IS_WEBVIEW2", False):
            key = id(view)
            adapter = self._webview2.get(key)
            if adapter is None:
                adapter = _WebView2DownloadAdapter(self.window, view)
                self._webview2[key] = adapter
            try:
                adapter.track()
            except Exception:
                pass
            return
        try:
            self._hook_downloads(view)
        except Exception:
            pass

    def pump_main(self, seconds=0.1):
        pump(seconds)

    def list(self):
        downloads = self.downloads()
        for adapter in self._webview2.values():
            downloads.extend(adapter.downloads())
        return downloads

    def wait(self, timeout=30.0):
        try:
            timeout = float(timeout)
        except (TypeError, ValueError):
            timeout = 30.0
        timeout = max(0.1, min(120.0, timeout))
        if self._webview2:
            adapter = next(iter(self._webview2.values()))
            try:
                return adapter.wait_for_download(timeout)
            except TimeoutException:
                return {
                    "timed_out": True,
                    "waited_seconds": timeout,
                    "downloads": self.list(),
                }
            except Exception as exc:
                raise BrowserToolError(
                    str(exc).strip() or "The browser download failed.")
        started = time.monotonic()
        deadline = started + timeout
        state = self._download_state()
        while True:
            for record in state["records"]:
                if record.get("claimed"):
                    continue
                if record.get("status") == "finished":
                    record["claimed"] = True
                    result = self._public_download(record)
                    result["waited_seconds"] = round(
                        time.monotonic() - started, 2)
                    return result
                if record.get("status") == "failed":
                    record["claimed"] = True
                    raise BrowserToolError(
                        record.get("error")
                        or "The browser download failed.")
                if record.get("status") == "cancelled":
                    record["claimed"] = True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return {
                    "timed_out": True,
                    "waited_seconds": round(time.monotonic() - started, 2),
                    "downloads": self.downloads(),
                }
            pump(min(0.1, remaining))


def tracker_for(window):
    tracker = getattr(window, "_ws_ai_downloads", None)
    if tracker is None:
        tracker = AIDownloads(window)
        try:
            window._ws_ai_downloads = tracker
        except Exception:
            pass
    return tracker


def track(window, view):
    return tracker_for(window).track(view)


def list_downloads(window):
    return {"downloads": tracker_for(window).list()}


def wait_for_download(window, arguments):
    try:
        timeout = float(arguments.get("timeout", 30))
    except (TypeError, ValueError):
        timeout = 30.0
    result = tracker_for(window).wait(timeout=timeout)
    result["downloads"] = tracker_for(window).list()
    return result
