# -*- coding: utf-8 -*-
"""Driver lifecycle and the worker-thread/main-loop bridge."""

import threading
import time

from gi.repository import Gio, GLib

from webstudio.browser.builtin.common import (
    JOB_TIMEOUT, JavascriptException, NoSuchWindowException,
    StaleElementReferenceException, TimeoutException, WebDriverException,
    WebKit,
)
from webstudio.browser.builtin.dialogs import DialogBroker
from webstudio.browser.builtin.jobs import _Job, _run_job
from webstudio.browser.builtin.script import (
    _decode, _wrap, _wrap_async, javascript_to_python,
)


class BuiltinMainLoopMixin:

    def __init__(self, window):
        self.window = window
        self._views = {}           # handle -> WebKit.WebView
        self._key_to_handle = {}   # id(view) -> handle
        self._order = []           # [(handle, view, page)] in tab order
        self._handle_seq = 0
        self._current_handle = None
        self._frame_path = []
        self._created = set()      # handles opened by the automation itself
        self._closed = False
        self._implicit_wait = 0.0

    def _broker(self):
        broker = getattr(self.window, "_ws_dialog_broker", None)
        if broker is None:
            broker = DialogBroker(self.window)
            try:
                self.window._ws_dialog_broker = broker
            except Exception:
                pass
        return broker

    def _submit(self, fn, label="operation", timeout=None, interruptible=True):
        if self._closed:
            raise WebDriverException("The built-in browser session is closed (driver.quit() was called).")
        if interruptible and getattr(self.window, "stop_requested", False):
            raise TimeoutException("Stopped by user before %s" % label)
        if timeout is None:
            timeout = JOB_TIMEOUT
        if threading.current_thread() is threading.main_thread():
            # Already on the GTK main thread: run inline instead of deadlocking
            # against our own idle callback.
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
                raise TimeoutException("Timed out after %.0fs while %s" % (timeout, label))
        if job.error is not None:
            raise job.error
        return job.result

    @staticmethod
    def _main_context():
        ctx = None
        try:
            ctx = GLib.MainContext.get_thread_default()
        except Exception:
            ctx = None
        return ctx or GLib.MainContext.default()

    def _pump(self, state, keys, timeout, label):
        """Iterate the GTK main loop until `state` gains one of `keys`."""
        ctx = self._main_context()
        deadline = time.monotonic() + timeout
        while not any(k in state for k in keys):
            if getattr(self.window, "stop_requested", False):
                raise TimeoutException("Stopped by user while %s" % label)
            if time.monotonic() > deadline:
                raise TimeoutException("Timed out after %.0fs while %s" % (timeout, label))
            if ctx.pending():
                ctx.iteration(False)
            else:
                time.sleep(0.002)

    def pump_main(self, seconds=0.2):
        """Iterate the GTK main loop for a moment.

        Polling loops (``WebDriverWait``-style) that run on the main thread
        have to keep the loop moving or page timers, loads and dialog signals
        never fire.  On the worker thread this is only a short pause: GTK and
        WebKit may be touched from the main loop alone.
        """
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

    def _run_on(self, view, script, timeout=None, label="JavaScript"):
        if timeout is None:
            timeout = JOB_TIMEOUT
        state = {}
        pw = self.window
        previous = getattr(pw, "_ws_eval_view", None)
        pw._ws_eval_view = view
        try:
            def _callback(source, result, data=None):
                try:
                    state["value"] = view.evaluate_javascript_finish(result)
                except Exception as exc:
                    state["error"] = exc

            try:
                view.evaluate_javascript(script, -1, None, None, None, _callback, None)
            except Exception as err:
                msg = getattr(err, "message", None) or str(err)
                raise JavascriptException("JavaScript could not be evaluated: %s" % msg)
            self._pump(state, ("value", "error"), timeout, label)
        finally:
            pw._ws_eval_view = previous
        if "error" in state:
            err = state["error"]
            msg = getattr(err, "message", None) or str(err)
            raise JavascriptException("JavaScript error: %s" % msg)
        return _decode(javascript_to_python(state.get("value")))

    def _run_async_on(self, view, script, timeout=None, label="async JavaScript"):
        """Run a page-side async function and wait for its promise/callback."""
        if timeout is None:
            timeout = JOB_TIMEOUT
        state = {}
        pw = self.window
        previous = getattr(pw, "_ws_eval_view", None)
        pw._ws_eval_view = view
        cancellable = Gio.Cancellable.new()

        def _callback(source, result, data=None):
            try:
                state["value"] = view.call_async_javascript_function_finish(result)
            except Exception as exc:
                state["error"] = exc

        try:
            try:
                view.call_async_javascript_function(
                    script, -1, None, None, None, cancellable, _callback, None)
            except Exception as err:
                msg = getattr(err, "message", None) or str(err)
                raise JavascriptException(
                    "JavaScript could not be evaluated: %s" % msg)
            try:
                self._pump(state, ("value", "error"), timeout, label)
            except TimeoutException:
                # A never-resolving promise must not leave WebKit running the
                # script after the action has already failed or been stopped.
                cancellable.cancel()
                raise
        finally:
            pw._ws_eval_view = previous
        if "error" in state:
            err = state["error"]
            msg = getattr(err, "message", None) or str(err)
            raise JavascriptException("JavaScript error: %s" % msg)
        return _decode(javascript_to_python(state.get("value")))

    def _js_async_on(self, handle, body, label="async JavaScript",
                     timeout=None, missing="window", args_json="[]",
                     frame_path=None):
        if handle and self._current_handle and handle != self._current_handle:
            raise StaleElementReferenceException(
                "The element belongs to a different tab. Switch back to that "
                "tab before using it.")
        script = _wrap_async(body, args_json, frame_path)

        def job():
            _handle, view = self._view_main(handle, missing=missing)
            return self._run_async_on(view, script, timeout, label)

        return self._submit(job, label, timeout)

    def _js_async(self, body, label="async JavaScript", timeout=None,
                  args_json="[]", frame_path=None):
        return self._js_async_on(
            self._current_handle, body, label, timeout,
            args_json=args_json, frame_path=frame_path)

    def _js_on(self, handle, body, label="JavaScript", timeout=None, missing="window"):
        # WebDriver element references are scoped to the window that created
        # them.  Fail immediately instead of silently evaluating the token in
        # another tab's JavaScript context.
        if handle and self._current_handle and handle != self._current_handle:
            raise StaleElementReferenceException(
                "The element belongs to a different tab. Switch back to that "
                "tab before using it.")
        script = _wrap(body)

        def job():
            _handle, view = self._view_main(handle, missing=missing)
            return self._run_on(view, script, timeout, label)

        return self._submit(job, label, timeout)

    def _js(self, body, label="JavaScript", timeout=None):
        return self._js_on(self._current_handle, body, label, timeout)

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
                if child is not None and hasattr(child, "evaluate_javascript"):
                    entries.append((page, child))

        live = {id(view) for _page, view in entries}
        for handle in list(self._views):
            view = self._views[handle]
            if id(view) not in live:
                self._key_to_handle.pop(id(view), None)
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
        for page, view in entries:
            key = id(view)
            handle = self._key_to_handle.get(key)
            if handle is None:
                handle = "builtin-%d" % self._handle_seq
                self._handle_seq += 1
                self._key_to_handle[key] = handle
                self._views[handle] = view
                self._broker().hook(view)
                installer = getattr(self, "_install_file_chooser", None)
                if callable(installer):
                    try:
                        installer(view)
                    except Exception:
                        pass
                download_hook = getattr(self, "_hook_downloads", None)
                if callable(download_hook):
                    try:
                        download_hook(view)
                    except Exception:
                        pass
            if page is selected_page:
                selected_handle = handle
            order.append((handle, view, page))
        self._order = order

        if self._current_handle not in self._views:
            self._current_handle = selected_handle or (order[-1][0] if order else None)
            self._frame_path = []
        return order

    def _resolve_current_main(self):
        self._sync_views_main()
        if not self._order:
            pw = self.window
            if not hasattr(pw, "create_browser_tab"):
                raise NoSuchWindowException("The embedded browser panel is not available.")
            pw.create_browser_tab("about:blank", select=True)
            self._sync_views_main()
        if not self._order:
            raise NoSuchWindowException(
                "No embedded browser tab is available (WebKitGTK is missing).")
        view = self._views.get(self._current_handle)
        if view is None:
            self._current_handle = self._order[-1][0]
            view = self._views.get(self._current_handle)
        if view is None:
            raise NoSuchWindowException("No embedded browser tab is available.")
        return self._current_handle, view

    def _view_main(self, handle, missing="window"):
        self._sync_views_main()
        if not handle:
            handle = self._current_handle
        view = self._views.get(handle) if handle else None
        if view is None:
            if missing == "stale":
                raise StaleElementReferenceException(
                    "The element belongs to a tab that is no longer open.")
            raise NoSuchWindowException("No tab is open (handle %r)." % (handle,))
        return handle, view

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
            self._resolve_current_main()
            self._broker().reset()

        self._submit(job, "attach to the built-in browser")
        print("Built-in browser driver attached to the embedded browser panel.")

    def implicitly_wait(self, seconds):
        try:
            self._implicit_wait = float(seconds)
        except (TypeError, ValueError):
            self._implicit_wait = 0.0

    def set_page_load_timeout(self, seconds):
        self._page_load_timeout = seconds

    def set_script_timeout(self, seconds):
        self._script_timeout = seconds
