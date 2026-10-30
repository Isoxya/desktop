# -*- coding: utf-8 -*-
"""Navigation and document properties for the WebView2 CDP driver."""

import time
import urllib.parse

from webstudio.browser.compat import (
    LoadFailureException, TimeoutException,
)
from webstudio.browser.webview2.mainloop import JOB_TIMEOUT, NAV_TIMEOUT


class WebView2NavigationMixin:

    @staticmethod
    def _validate_url(url):
        text = str(url or "").strip()
        if not text:
            raise LoadFailureException("The URL is empty.")
        try:
            parsed = urllib.parse.urlsplit(text)
        except ValueError as exc:
            raise LoadFailureException(
                "Invalid URL %r (%s)" % (text, exc)) from exc
        # WebView2 accepts about:, data:, file:, blob:, and normal web
        # schemes.  Reject only values that cannot be a navigation target at
        # all, rather than maintaining a narrow allow-list.
        if not parsed.scheme and not text.startswith(("/", "./", "../")):
            raise LoadFailureException(
                "Invalid URL %r (missing a scheme)." % (text,))

    def _wait_for_load(self, host, timeout, label):
        timeout = NAV_TIMEOUT if timeout is None else float(timeout)
        deadline = time.monotonic() + max(0.0, timeout)
        start = time.monotonic()
        state = host.get_load_state()
        start_events = int(state.get("events") or 0)
        while True:
            if getattr(self.window, "stop_requested", False):
                raise TimeoutException("Stopped by user while %s" % label)
            state = host.get_load_state()
            events = int(state.get("events") or 0)
            loading = bool(state.get("loading", False))
            if not loading and events > start_events:
                return True
            # Some WebView2 builds do not emit a completion event for
            # about:blank or a same-document navigation.  Do not hang on a
            # page that is already complete.
            if not loading and time.monotonic() - start >= 0.5:
                return True
            if time.monotonic() >= deadline:
                raise TimeoutException(
                    "Timed out after %.0fs while %s" % (timeout, label))
            self.pump_main(min(0.02, max(0.0, deadline - time.monotonic())))

    def _navigate(self, host, action, label, timeout=NAV_TIMEOUT):
        action()
        self._wait_for_load(host, timeout, label)

    def get(self, url):
        url = str(url)
        self._validate_url(url)

        def job():
            _handle, host = self._resolve_current_main()
            self._frame_path = []
            self._navigate(
                host, lambda: host.load_uri(url), "opening %s" % url)

        self._submit(job, "open %s" % url, timeout=NAV_TIMEOUT + JOB_TIMEOUT)

    def back(self):
        def job():
            _handle, host = self._resolve_current_main()
            if host.can_go_back():
                self._frame_path = []
                self._navigate(host, host.go_back, "going back in history")

        self._submit(job, "history back", timeout=NAV_TIMEOUT + JOB_TIMEOUT)

    def forward(self):
        def job():
            _handle, host = self._resolve_current_main()
            if host.can_go_forward():
                self._frame_path = []
                self._navigate(host, host.go_forward, "going forward in history")

        self._submit(job, "history forward", timeout=NAV_TIMEOUT + JOB_TIMEOUT)

    def refresh(self):
        def job():
            _handle, host = self._resolve_current_main()
            if host.get_uri():
                self._frame_path = []
                self._navigate(host, host.reload, "refreshing the page")

        self._submit(job, "refresh page", timeout=NAV_TIMEOUT + JOB_TIMEOUT)

    @property
    def title(self):
        def job():
            _handle, host = self._resolve_current_main()
            return str(host.get_title() or "")

        return self._submit(job, "page title")

    @property
    def current_url(self):
        def job():
            self.pump_main(0.02)
            _handle, host = self._resolve_current_main()
            return str(host.get_uri() or "")

        return self._submit(job, "current URL")

    @property
    def page_source(self):
        return str(self._js(
            "return {ok: wsEnc(document.documentElement ? "
            "document.documentElement.outerHTML : '')};",
            "page source") or "")


__all__ = ["WebView2NavigationMixin"]
