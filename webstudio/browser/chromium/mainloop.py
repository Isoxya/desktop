# -*- coding: utf-8 -*-
"""Worker-thread/main-loop bridge for the WebView2 CDP driver."""

import threading
import time

from gi.repository import GLib

from webstudio.browser.builtin.jobs import _Job, _run_job
from webstudio.browser.builtin.script import (
    _decode, _wrap, _wrap_async,
)
from webstudio.browser.compat import (
    JavascriptException, NoSuchWindowException,
    StaleElementReferenceException, TimeoutException,
    UnsupportedFeatureException, WebDriverException,
)
from webstudio.browser.chromium.cdp import (
    CDPCancelledError, CDPClosedError, CDPTimeoutError,
)


JOB_TIMEOUT = 30.0
NAV_TIMEOUT = 30.0


class WebView2MainLoopMixin:

    def __init__(self, window):
        self.window = window
        self._views = {}
        self._key_to_handle = {}
        self._order = []
        self._handle_seq = 0
        self._current_handle = None
        self._frame_path = []
        self._created = set()
        self._closed = False
        self._implicit_wait = 0.0
        self._script_timeout = None
        self._page_load_timeout = None
        self._dialog_broker = None
        self._downloads = None

    # -- dialog and download state --------------------------------------- #
    def _broker(self):
        if self._dialog_broker is None:
            from webstudio.browser.chromium.dialogs import (
                WebView2DialogBroker,
            )
            self._dialog_broker = WebView2DialogBroker(self)
        return self._dialog_broker

    # -- worker/main-loop bridge ----------------------------------------- #
    def _submit(self, fn, label="operation", timeout=None, interruptible=True):
        if self._closed:
            raise WebDriverException(
                "The embedded browser session is closed (driver.quit() was called).")
        if interruptible and getattr(self.window, "stop_requested", False):
            raise TimeoutException("Stopped by user before %s" % label)
        if timeout is None:
            timeout = JOB_TIMEOUT
        if threading.current_thread() is threading.main_thread():
            return fn()
        job = _Job(fn, label, interruptible)
        GLib.idle_add(_run_job, job)
        deadline = time.monotonic() + timeout
        while not job.event.wait(0.02):
            if job.interruptible and getattr(self.window, "stop_requested", False):
                job.abandoned = True
                raise TimeoutException("Stopped by user while %s" % label)
            if time.monotonic() > deadline:
                job.abandoned = True
                raise TimeoutException(
                    "Timed out after %.0fs while %s" % (timeout, label))
        if job.error is not None:
            raise job.error
        return job.result

    @staticmethod
    def _main_context():
        try:
            ctx = GLib.MainContext.get_thread_default()
        except Exception:
            ctx = None
        return ctx or GLib.MainContext.default()

    def _pump(self, state, keys, timeout, label):
        ctx = self._main_context()
        deadline = time.monotonic() + timeout
        while not any(key in state for key in keys):
            if getattr(self.window, "stop_requested", False):
                raise TimeoutException("Stopped by user while %s" % label)
            if time.monotonic() > deadline:
                raise TimeoutException(
                    "Timed out after %.0fs while %s" % (timeout, label))
            if ctx.pending():
                ctx.iteration(False)
            else:
                time.sleep(0.002)

    def pump_main(self, seconds=0.2):
        """Iterate the GTK main loop for a moment."""
        if threading.current_thread() is not threading.main_thread():
            time.sleep(float(seconds))
            return
        ctx = self._main_context()
        deadline = time.monotonic() + max(0.0, float(seconds))
        while time.monotonic() < deadline:
            if getattr(self.window, "stop_requested", False):
                return
            if ctx.pending():
                ctx.iteration(False)
            else:
                time.sleep(0.005)

    # -- CDP evaluation ---------------------------------------------------- #
    @staticmethod
    def _cdp(host):
        client = getattr(host, "cdp", None)
        if client is None:
            raise UnsupportedFeatureException(
                "The embedded browser CDP client is not available.")
        return client

    def _eval(self, host, script, timeout=None, await_promise=False):
        if timeout is None:
            timeout = JOB_TIMEOUT
        params = {
            "expression": script,
            "returnByValue": True,
            "awaitPromise": bool(await_promise),
        }
        try:
            result = self._cdp(host).call(
                "Runtime.evaluate", params, timeout=timeout)
        except CDPTimeoutError as exc:
            raise TimeoutException(
                "Timed out after %.0fs while evaluating JavaScript."
                % (timeout,)) from exc
        except CDPCancelledError as exc:
            raise TimeoutException("JavaScript evaluation was cancelled.") from exc
        except CDPClosedError as exc:
            raise WebDriverException(
                "The embedded browser session was closed.") from exc
        except Exception as exc:
            if isinstance(exc, (TimeoutException, WebDriverException)):
                raise
            raise JavascriptException(
                "JavaScript could not be evaluated: %s" % (exc,)) from exc
        details = result.get("exceptionDetails")
        if details:
            message = details.get("text") or "JavaScript evaluation failed"
            exception = details.get("exception") or {}
            description = exception.get("description")
            if description:
                message = description
            raise JavascriptException(str(message))
        remote = result.get("result") or {}
        return remote.get("value")

    def _run_on(self, host, script, timeout=None, label="JavaScript"):
        return _decode(self._eval(host, script, timeout))

    def _run_async_on(self, host, script, timeout=None, label="async JavaScript"):
        return _decode(self._eval(
            host, script, timeout, await_promise=True))

    def _js_async_on(self, handle, body, label="async JavaScript",
                     timeout=None, missing="window", args_json="[]",
                     frame_path=None):
        if handle and self._current_handle and handle != self._current_handle:
            raise StaleElementReferenceException(
                "The element belongs to a different tab. Switch back to that "
                "tab before using it.")
        # WebKit's async function runner accepts top-level ``await``.  CDP's
        # Runtime.evaluate does not unless REPL mode is enabled, so wrap the
        # same body in an async IIFE and await its returned promise instead.
        script = "(async function() {\n%s\n})()" % _wrap_async(
            body, args_json, frame_path)

        def job():
            _handle, host = self._view_main(handle, missing=missing)
            return self._run_async_on(host, script, timeout, label)

        return self._submit(job, label, timeout)

    def _js_async(self, body, label="async JavaScript", timeout=None,
                  args_json="[]", frame_path=None):
        return self._js_async_on(
            self._current_handle, body, label, timeout,
            args_json=args_json, frame_path=frame_path)

    def _js_on(self, handle, body, label="JavaScript", timeout=None,
               missing="window"):
        if handle and self._current_handle and handle != self._current_handle:
            raise StaleElementReferenceException(
                "The element belongs to a different tab. Switch back to that "
                "tab before using it.")
        script = _wrap(body)

        def job():
            _handle, host = self._view_main(handle, missing=missing)
            return self._run_on(host, script, timeout, label)

        return self._submit(job, label, timeout)

    def _js(self, body, label="JavaScript", timeout=None):
        return self._js_on(self._current_handle, body, label, timeout)

    # -- view/tab bookkeeping --------------------------------------------- #
    @staticmethod
    def _is_host(child):
        return bool(child is not None and (
            getattr(child, "IS_WEBVIEW2", False)
            or hasattr(child, "cdp")))

    def _prepare_host(self, host):
        if getattr(host, "_ws_driver_prepared", False):
            return
        wait = getattr(host, "wait_for_controller", None)
        if callable(wait):
            wait(15.0)
        client = self._cdp(host)
        subscriptions = []
        try:
            try:
                client.call("Page.enable")
            except Exception:
                pass
            try:
                client.call("Network.enable")
            except Exception:
                pass
            try:
                from webstudio.browser.ui.frame_scripts import (
                    NETWORK_IDLE_SCRIPT,
                )
                client.call(
                    "Page.addScriptToEvaluateOnNewDocument",
                    {"source": NETWORK_IDLE_SCRIPT},
                )
                client.call(
                    "Runtime.evaluate",
                    {"expression": NETWORK_IDLE_SCRIPT,
                     "returnByValue": True},
                )
            except Exception:
                pass
            broker = self._broker()
            subscriptions.append(client.subscribe(
                "Page.javascriptDialogOpening",
                lambda payload, h=host: broker.opened(h, payload),
            ))
            subscriptions.append(client.subscribe(
                "Page.javascriptDialogClosed",
                lambda payload, h=host: broker.closed(h, payload),
            ))
            prepare_downloads = getattr(self, "_prepare_downloads", None)
            if callable(prepare_downloads):
                prepare_downloads(host)
        except Exception:
            for subscription in subscriptions:
                try:
                    subscription.close()
                except Exception:
                    pass
            raise
        host._ws_cdp_subscriptions = subscriptions
        host._ws_driver_prepared = True

    def _sync_views_main(self):
        pw = self.window
        tab_view = getattr(pw, "browser_tab_view", None)
        entries = []
        if tab_view is not None:
            try:
                n_pages = tab_view.get_n_pages()
            except Exception:
                n_pages = 0
            for i in range(n_pages):
                page = tab_view.get_nth_page(i)
                child = page.get_child() if page is not None else None
                if self._is_host(child):
                    entries.append((page, child))

        live = {id(host) for _page, host in entries}
        for handle in list(self._views):
            host = self._views[handle]
            if id(host) not in live:
                self._key_to_handle.pop(id(host), None)
                self._views.pop(handle, None)
                self._created.discard(handle)

        selected_page = None
        if tab_view is not None:
            try:
                selected_page = tab_view.get_selected_page()
            except Exception:
                selected_page = None

        order = []
        selected_handle = None
        for page, host in entries:
            key = id(host)
            handle = self._key_to_handle.get(key)
            if handle is None:
                handle = "webview2-%d" % self._handle_seq
                self._handle_seq += 1
                self._key_to_handle[key] = handle
                self._views[handle] = host
                self._broker().hook(host)
            selected = page is selected_page
            # A background WebView2 tab can be unrealized and therefore have
            # no controller yet.  Preparing it would wait out the controller
            # timeout; prepare it when it gains a controller or is selected.
            # Re-preparing after a reparent is required because the host
            # recreates its controller and drops the old CDP subscriptions.
            if (not getattr(host, "_ws_driver_prepared", False)
                    and getattr(host, "_ws_driver_error", None) is None
                    and (selected
                         or getattr(host, "controller", None) is not None)):
                try:
                    self._prepare_host(host)
                except Exception as exc:
                    host._ws_driver_error = exc
                    print("Embedded browser driver could not prepare a tab: %s" % (exc,))
            if selected:
                selected_handle = handle
            order.append((handle, host, page))
        self._order = order

        if self._current_handle not in self._views:
            self._current_handle = selected_handle or (
                order[-1][0] if order else None)
            self._frame_path = []
        return order

    def _resolve_current_main(self):
        self._sync_views_main()
        if not self._order:
            pw = self.window
            if not hasattr(pw, "create_browser_tab"):
                raise NoSuchWindowException(
                    "The embedded browser panel is not available.")
            pw.create_browser_tab("about:blank", select=True)
            self._sync_views_main()
        if not self._order:
            raise NoSuchWindowException(
                "No embedded browser tab is available.")
        host = self._views.get(self._current_handle)
        if host is None:
            self._current_handle = self._order[-1][0]
            host = self._views.get(self._current_handle)
        if host is None:
            raise NoSuchWindowException("No embedded browser tab is available.")
        if getattr(host, "_ws_driver_error", None) is not None:
            raise host._ws_driver_error
        return self._current_handle, host

    def _view_main(self, handle, missing="window"):
        self._sync_views_main()
        if not handle:
            handle = self._current_handle
        host = self._views.get(handle) if handle else None
        if host is None:
            if missing == "stale":
                raise StaleElementReferenceException(
                    "The element belongs to a tab that is no longer open.")
            raise NoSuchWindowException(
                "No tab is open (handle %r)." % (handle,))
        if getattr(host, "_ws_driver_error", None) is not None:
            raise host._ws_driver_error
        return handle, host

    def _ensure_visible_main(self):
        pw = self.window
        detached = getattr(pw, "detached_browser_window", None)
        if detached is not None:
            try:
                detached.present()
            except Exception:
                pass
            return
        split = getattr(pw, "overlay_split_view", None)
        if split is not None:
            try:
                if not split.get_show_sidebar():
                    split.set_show_sidebar(True)
            except Exception:
                pass

    def startup(self):
        def job():
            self._ensure_visible_main()
            self._sync_views_main()
            _handle, host = self._resolve_current_main()
            self._prepare_host(host)
            self._broker().reset()

        self._submit(job, "attach to the embedded browser")
        print("Embedded browser driver attached to the browser panel.")

    def implicitly_wait(self, seconds):
        try:
            self._implicit_wait = float(seconds)
        except (TypeError, ValueError):
            self._implicit_wait = 0.0

    def set_page_load_timeout(self, seconds):
        self._page_load_timeout = seconds

    def set_script_timeout(self, seconds):
        self._script_timeout = seconds


__all__ = ["JOB_TIMEOUT", "NAV_TIMEOUT", "WebView2MainLoopMixin"]
