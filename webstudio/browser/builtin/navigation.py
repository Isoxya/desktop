# -*- coding: utf-8 -*-
"""Page navigation and document properties."""

from gi.repository import GLib

from webstudio.browser.builtin.common import (
    JOB_TIMEOUT, NAV_TIMEOUT, LoadFailureException, WebKit,
)


class BuiltinNavigationMixin:

    @staticmethod
    def _validate_url(url):
        try:
            parse = GLib.Uri.parse
            flags = GLib.UriFlags.NONE
        except AttributeError:
            return
        try:
            parse(url, flags)
        except (AttributeError, TypeError):
            return  # unexpected GLib API: let WebKit decide instead
        except Exception as exc:
            raise LoadFailureException("Invalid URL %r (%s)" % (url, exc))

    def _navigate(self, view, action, label, timeout=NAV_TIMEOUT):
        state = {}

        def on_changed(_view, event):
            try:
                if event == WebKit.LoadEvent.FINISHED:
                    state["done"] = True
            except Exception:
                state["done"] = True

        def on_failed(_view, *args):
            for arg in args:
                if isinstance(arg, GLib.Error):
                    state["error"] = arg
            state["done"] = True

        conn = [view.connect("load-changed", on_changed)]
        try:
            conn.append(view.connect("load-failed", on_failed))
        except Exception:
            conn.append(None)
        try:
            action()
            self._pump(state, ("done",), timeout, label)
        finally:
            for cid in conn:
                if cid is not None:
                    try:
                        view.disconnect(cid)
                    except Exception:
                        pass
        err = state.get("error")
        if err is not None:
            raise LoadFailureException(
                "%s failed: %s" % (label, getattr(err, "message", err)))

    def get(self, url):
        url = str(url)
        self._validate_url(url)

        def job():
            _handle, view = self._resolve_current_main()
            self._frame_path = []
            self._navigate(view, lambda: view.load_uri(url), "opening %s" % url)

        self._submit(job, "open %s" % url, timeout=NAV_TIMEOUT + JOB_TIMEOUT)

    def back(self):
        def job():
            _handle, view = self._resolve_current_main()
            if view.can_go_back():
                self._frame_path = []
                self._navigate(view, view.go_back, "going back in history")

        self._submit(job, "history back", timeout=NAV_TIMEOUT + JOB_TIMEOUT)

    def forward(self):
        def job():
            _handle, view = self._resolve_current_main()
            if view.can_go_forward():
                self._frame_path = []
                self._navigate(view, view.go_forward, "going forward in history")

        self._submit(job, "history forward", timeout=NAV_TIMEOUT + JOB_TIMEOUT)

    def refresh(self):
        def job():
            _handle, view = self._resolve_current_main()
            if view.get_uri():
                self._frame_path = []
                self._navigate(view, view.reload, "refreshing the page")

        self._submit(job, "refresh page", timeout=NAV_TIMEOUT + JOB_TIMEOUT)

    @property
    def title(self):
        return str(self._js("return {ok: wsEnc(document.title)};", "page title") or "")

    @property
    def current_url(self):
        def job():
            # Let queued load events apply first: on the main thread nothing
            # else is pumping the loop while callers poll.
            self.pump_main(0.02)
            _handle, view = self._resolve_current_main()
            return view.get_uri() or ""

        return self._submit(job, "current URL")

    @property
    def page_source(self):
        return str(self._js(
            "return {ok: wsEnc(document.documentElement ? document.documentElement.outerHTML : '');}",
            "page source") or "")
