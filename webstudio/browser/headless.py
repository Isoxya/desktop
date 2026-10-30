# -*- coding: utf-8 -*-
"""Headless embedded browser window for CLI and unattended runs.

This is a minimal GTK application surface that owns an embedded browser view
inside an ``Adw.TabView``, without any visible window decoration or browser
chrome.  On Linux the view is ``WebKit.WebView``; on Windows it will be a
WebView2 host.  It satisfies the runtime protocol used by the action
interpreter and the built-in driver:

* ``ui_queue`` — run events are posted here instead of to GTK widgets
* ``active_driver`` / ``active_process`` — current automation state
* ``check_pause_and_stop()`` — consulted between actions
* ``create_browser_tab()`` / ``create_browser_webview()`` — driver tab creation
* ``start()`` / ``stop()`` — driver attach/detach lifecycle

No ``webstudio.ui`` modules are imported, so this file stays importable by a
headless CLI entry point that never opens the application window.
"""

import os
import queue
import signal
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

try:
    gi.require_version("WebKit", "6.0")
    from gi.repository import WebKit
    HAS_WEBKIT = True
except Exception:
    # Windows and machines without WebKitGTK must still be able to import the
    # CLI and report a clear capability error when a browser run is requested.
    WebKit = None
    HAS_WEBKIT = False

from gi.repository import Gtk, Adw

from webstudio.browser.ui.session import network_session


class HeadlessWindow:
    """A display-less GTK window that hosts one or more browser views.

    The window is created hidden and never shown.  It is the browser surface
    for CLI and headless automation runs; it is not the application window
    used by the GUI.
    """

    def __init__(self):
        # Constructing the headless window must not require a browser backend:
        # a project with no browser actions still has to run on Windows before
        # the WebView2 host exists.  A browser action asks for a tab later and
        # gets a clear backend error there.
        # Offscreen mode avoids needing an X11/Wayland compositor on servers
        # and CI.  WebKitGTK still renders pages and runs JavaScript; it just
        # never composites to a visible surface.
        if os.environ.get("WEBSTUDIO_HEADLESS_OFFSCREEN") == "1":
            try:
                Gtk.init_check()
            except Exception:
                pass
        else:
            Gtk.init_check()

        self.window = Gtk.Window()
        self.window.set_default_size(800, 600)
        self.window.set_opacity(0.0)
        self.window.set_visible(False)

        self.browser_tab_view = Adw.TabView()
        self.browser_tab_view.set_vexpand(True)
        self.window.set_child(self.browser_tab_view)

        # Runtime protocol surface ----------------------------------------- #
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False
        self.is_running = False
        # Pause is checked between actions, matching the editor's runner.
        self.is_paused = False
        self.pause_cond = threading.Condition()
        self.run_id = ""
        self.state_file_path = None
        self.web_view = None
        self._ws_eval_view = None
        self._ws_dialog_broker = None
        self.detached_browser_window = None
        self.overlay_split_view = None
        self._shutting_down = False

        # Application-wide execution config (defaults only; headless has no
        # Preferences window).  The interpreter reads this through
        # execution_config().
        self.default_webdriver_config = {
            "max_loop_iterations": 10000,
            "run_timeout": 0,
            "run_journal": False,
            "failure_snapshots": False,
        }
        self.webdriver_config = {
            "browser": "Builtin",
            "browser_type": "builtin",
            "builtin_profile": "Default",
            "default_selector": "XPath",
        }

        self._profile_name = "Default"
        # A run that must not share its Incognito session with another gives
        # it a scope (its run id); empty uses the one shared session.
        self.incognito_scope = ""

    # -- GTK surface ------------------------------------------------------- #
    def scoped_profile_name(self, name):
        """``name``, with this window's own Incognito session when it has one.

        Any request for Incognito, including one from an action, gets the
        window's session, so a run never reaches into another's.
        """
        from webstudio.browser import profiles
        scope = getattr(self, "incognito_scope", "")
        if (scope and profiles.is_incognito(name)
                and not profiles.incognito_scope(name)):
            return profiles.scoped_incognito(scope)
        return name

    def selected_profile_name(self):
        """Profile named by the project config, falling back to Default."""
        cfg = getattr(self, "webdriver_config", None)
        if isinstance(cfg, dict):
            name = str(cfg.get("builtin_profile") or "").strip()
            if name:
                return self.scoped_profile_name(name)
        return self.scoped_profile_name(self._profile_name or "Default")

    def reset_incognito_session(self):
        """Close Incognito tabs and discard their throwaway data.

        Call on the GTK main thread.  ``stop()`` may run on a worker thread,
        so it only deletes the directory; this closes the live views that
        could otherwise keep writing into it.
        """
        return self._reset_incognito_session()

    def _reset_incognito_session(self):
        """Close Incognito tabs and discard their throwaway data."""
        from webstudio.browser import profiles
        if not profiles.is_incognito(self.selected_profile_name()):
            return False
        tab_view = getattr(self, "browser_tab_view", None)
        if tab_view is not None:
            for i in range(tab_view.get_n_pages() - 1, -1, -1):
                page = tab_view.get_nth_page(i)
                if page is not None:
                    try:
                        tab_view.close_page(page)
                    except Exception as exc:
                        print(f"Could not close an Incognito tab: {exc}")
        profiles.reset_incognito(
            profiles.incognito_scope(self.selected_profile_name()))
        self.sync_browser_active_view()
        return True

    def create_browser_webview(self, profile_name=None):
        """Create a browser host bound to one built-in profile."""
        from webstudio.browser.backends import (
            WEBVIEW2, select_backend, unavailable_message,
        )
        from webstudio.browser import profiles

        backend = select_backend()
        if not backend.available:
            raise RuntimeError(unavailable_message(backend))
        name = profiles.sanitize_profile_name(self.scoped_profile_name(
            profile_name or self.selected_profile_name()))
        if backend.name == WEBVIEW2:
            from webstudio.browser.webview2.host import WebView2Host
            host = WebView2Host(profile_name=name)
            host._ws_profile_name = name
            return host
        if not HAS_WEBKIT:
            raise RuntimeError(unavailable_message(backend))
        session = network_session(name)
        view = WebKit.WebView(network_session=session)

        actual = view.get_network_session()
        if actual is not session:
            raise RuntimeError(
                "WebKit ignored the requested network session for "
                f"profile '{name}'.")
        try:
            base_dir = actual.get_website_data_manager().get_base_data_directory()
        except Exception:
            base_dir = None
        from webstudio.browser.profiles.paths import profile_dirs
        from webstudio.browser.profiles.names import sanitize_profile_name
        data_dir = profile_dirs(sanitize_profile_name(name))[0]
        if base_dir and os.path.realpath(base_dir) != os.path.realpath(data_dir):
            raise RuntimeError(
                f"Profile '{name}' opened with the wrong data directory: "
                f"{base_dir} (expected {data_dir}).")

        view._ws_profile_name = name
        view._ws_profile_session = session
        view._ws_profile_data_dir = data_dir
        return view

    def create_browser_tab(self, url=None, select=True, profile_name=None,
                           record_open=False):
        """Append a WebKit-backed page to the headless tab view."""
        if url is None:
            url = "about:blank"

        try:
            child = self.create_browser_webview(profile_name)
        except Exception as exc:
            raise RuntimeError(
                f"Could not open headless browser tab for profile "
                f"{profile_name or self._profile_name}: {exc}") from exc

        child.set_vexpand(True)
        child.set_hexpand(True)

        page = self.browser_tab_view.append(child)
        page.set_title("New Tab")
        page.set_tooltip("New Tab")
        if getattr(child, "_ws_profile_name", None):
            page._ws_profile_name = child._ws_profile_name

        if getattr(child, "IS_WEBVIEW2", False):
            # A WebView2 controller needs a realized Win32 surface.  The
            # headless window stays transparent and is never presented to the
            # user, but mapping it gives the host an HWND.
            try:
                self.window.set_opacity(0.0)
                self.window.present()
            except Exception:
                pass

        child.load_uri(url)

        if select:
            self.browser_tab_view.set_selected_page(page)
            self.sync_browser_active_view()

        return page

    def sync_browser_active_view(self):
        """Point ``web_view`` at the selected tab."""
        page = self.browser_tab_view.get_selected_page() if self.browser_tab_view is not None else None
        child = page.get_child() if page is not None else None
        self.web_view = child if hasattr(child, "evaluate_javascript") else None

    # -- runtime protocol -------------------------------------------------- #
    def check_pause_and_stop(self):
        """Return ``True`` when the current run should stop.

        Checked between actions by ``FlowState.should_stop``.  When a caller
        pauses the run (the project manager's pause button), this blocks until
        the run resumes or stops.  ``stop()`` sets the stop flag and wakes the
        paused run.
        """
        if self.stop_requested:
            return True
        with self.pause_cond:
            while self.is_paused and not self.stop_requested:
                self.pause_cond.wait(0.1)
        return bool(self.stop_requested)

    def enqueue_event(self, event):
        """Post one run event to the headless event queue."""
        self.ui_queue.put(event)

    def drain_events(self):
        """Return all queued events and clear the queue."""
        events = []
        while True:
            try:
                events.append(self.ui_queue.get_nowait())
            except queue.Empty:
                break
        return events

    # -- lifecycle --------------------------------------------------------- #
    def start(self):
        """Create the first headless tab and attach the driver protocol.

        The tab is only created when a browser backend is available.  A run
        that never touches the browser therefore works on Windows even before
        the WebView2 host exists; the first browser action reports the missing
        backend instead.
        """
        if self.active_driver is not None:
            return self.active_driver
        from webstudio.browser.backends import select_backend
        if not select_backend().available:
            return self
        self._reset_incognito_session()
        self.create_browser_tab("about:blank", select=True)
        return self

    def stop(self):
        """Request a stop and detach any active driver."""
        self.stop_requested = True
        with self.pause_cond:
            self.is_paused = False
            self.pause_cond.notify_all()
        driver = self.active_driver
        if driver is not None:
            self.active_driver = None
            try:
                driver.quit()
            except Exception:
                pass
        try:
            from webstudio.browser import profiles
            selected = self.selected_profile_name()
            if profiles.is_incognito(selected):
                profiles.reset_incognito(profiles.incognito_scope(selected))
        except Exception as exc:
            print(f"Could not reset the Incognito browser session: {exc}")

    # -- signal handling --------------------------------------------------- #
    def install_signal_handlers(self):
        """Treat SIGINT/SIGTERM as stop requests during a run."""

        def _handle(_signum, _frame):
            self.stop_requested = True

        signal.signal(signal.SIGINT, _handle)
        signal.signal(signal.SIGTERM, _handle)


__all__ = ["HeadlessWindow"]
