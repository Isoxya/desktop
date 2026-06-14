# -*- coding: utf-8 -*-
"""Window, tab, alert and shutdown operations."""

import threading
import time

from gi.repository import GLib

from webstudio.browser.builtin.common import (
    NoSuchWindowException, TimeoutException,
)
from webstudio.browser.builtin.element import SwitchTo


class BuiltinWindowMixin:

    def _window_main(self):
        return getattr(self.window, "detached_browser_window", None) or self.window

    def maximize_window(self):
        def job():
            win = self._window_main()
            if hasattr(win, "maximize"):
                win.maximize()

        self._submit(job, "maximize window")

    def minimize_window(self):
        def job():
            win = self._window_main()
            if hasattr(win, "iconify"):
                win.iconify()
            elif hasattr(win, "minimize"):
                win.minimize()

        self._submit(job, "minimize window")

    def fullscreen_window(self):
        def job():
            win = self._window_main()
            if hasattr(win, "fullscreen"):
                win.fullscreen()

        self._submit(job, "fullscreen window")

    def set_window_size(self, width, height):
        width, height = int(width), int(height)

        def job():
            win = self._window_main()
            try:
                if hasattr(win, "is_maximized") and win.is_maximized() and hasattr(win, "unmaximize"):
                    win.unmaximize()
            except Exception:
                pass
            win.set_default_size(width, height)
            try:
                win.resize(width, height)
            except Exception:
                pass

        self._submit(job, "resize window")

    @property
    def window_handles(self):
        return [handle for handle, _view, _page in self._submit(
            lambda: self._sync_views_main(), "list tabs")]

    @property
    def current_window_handle(self):
        self._submit(lambda: self._sync_views_main(), "current tab")
        if self._current_handle is None:
            raise NoSuchWindowException("No tab is open.")
        return self._current_handle

    @property
    def switch_to(self):
        return SwitchTo(self)

    def wait_for_alert(self, timeout=20.0):
        """Poll until a page dialog is open (``EC.alert_is_present`` equivalent).

        Dialogs that are still pending win over just-answered ones, so a
        follow-up dialog is never masked by the recent-answer grace window;
        an already-answered dialog is still returned after a short grace so a
        late "Accept Alert" no-ops instead of failing the automation.
        """
        timeout = max(0.1, float(timeout))
        start = time.monotonic()
        deadline = start + timeout
        while True:
            if getattr(self.window, "stop_requested", False):
                raise TimeoutException(
                    "Stopped by user while waiting for a JavaScript dialog.")
            broker = self._broker()
            alert = broker.take_open_alert()
            if alert is not None:
                return alert
            now = time.monotonic()
            if now - start >= 0.35:
                late = broker.take_alert()
                if late is not None:
                    return late
            if now >= deadline:
                raise TimeoutException(
                    "No JavaScript dialog was opened within %.1f seconds." % timeout)
            if threading.current_thread() is threading.main_thread():
                self.pump_main(0.1)
            else:
                time.sleep(0.1)

    @staticmethod
    def _page_for(tab_view, view):
        """``Adw.TabView.get_page()`` that stays silent when ``view`` is gone.

        The stock getter asserts (GLib CRITICAL) for children that no longer
        belong to the view, which happens routinely while a close is still
        finishing, so membership is proven first with a page scan.
        """
        if tab_view is None or view is None:
            return None
        try:
            for i in range(tab_view.get_n_pages()):
                # get_nth_page() hands out the Adw.TabPage; its get_child() is
                # the widget get_page() would have been given.
                page = tab_view.get_nth_page(i)
                if page is not None and page.get_child() is view:
                    return page
        except Exception:
            return None
        return None

    @staticmethod
    def _wait_view_gone(tab_view, view, timeout=3.0):
        """Iterate the loop until libadwaita really dropped the tab."""
        deadline = time.monotonic() + timeout
        ctx = GLib.MainContext.default()
        while BuiltinWindowMixin._page_for(tab_view, view) is not None:
            if time.monotonic() >= deadline:
                return False
            if ctx.pending():
                ctx.iteration(False)
            else:
                time.sleep(0.005)
        return True

    def close(self):
        def job():
            handle, view = self._resolve_current_main()
            tab_view = getattr(self.window, "browser_tab_view", None)
            if tab_view is None:
                raise NoSuchWindowException("The embedded browser panel is not available.")
            page = self._page_for(tab_view, view)
            if page is None:
                raise NoSuchWindowException("The current tab is not available.")
            tab_view.close_page(page)
            self._wait_view_gone(tab_view, view)
            self._created.discard(handle)
            self._sync_views_main()
            self._frame_path = []
            return True

        self._submit(job, "close tab")

    def quit(self):
        if self._closed:
            return
        try:
            def job():
                self._sync_views_main()
                cancel_downloads = getattr(self, "cancel_downloads", None)
                if callable(cancel_downloads):
                    try:
                        cancel_downloads()
                    except Exception:
                        pass
                unhook_downloads = getattr(self, "_unhook_downloads", None)
                if callable(unhook_downloads):
                    try:
                        unhook_downloads()
                    except Exception:
                        pass
                try:
                    self._broker().resolve_all()
                except Exception:
                    pass
                tab_view = getattr(self.window, "browser_tab_view", None)
                if tab_view is not None:
                    for handle in list(self._created):
                        view = self._views.get(handle)
                        if view is None:
                            continue
                        page = self._page_for(tab_view, view)
                        if page is not None:
                            try:
                                tab_view.close_page(page)
                                self._wait_view_gone(tab_view, view, 2.0)
                            except Exception:
                                pass
                self._created.clear()
                self._sync_views_main()
                return True

            # Closing is part of stopping: it must still run after the
            # runner raised stop_requested.
            self._submit(job, "close browser session", timeout=15.0,
                         interruptible=False)
        finally:
            self._closed = True
