# -*- coding: utf-8 -*-
"""Embedded browser tabs, their web views and navigation state."""

import os

from gi.repository import Gtk, Adw, GLib

from webstudio.browser.ui.frame_scripts import FRAME_SCRIPT, NETWORK_IDLE_SCRIPT


class BrowserTabsMixin:
    def on_web_title_changed(self, web_view, pspec):
        tab_view = getattr(self, "browser_tab_view", None)
        if tab_view is None:
            return
        # A view that is mid-close no longer belongs to the tab view; get_page()
        # would assert, so membership is proven with a scan first.
        page = None
        try:
            for i in range(tab_view.get_n_pages()):
                candidate = tab_view.get_nth_page(i)
                if candidate is not None and candidate.get_child() is web_view:
                    page = candidate
                    break
        except Exception:
            page = None
        if page is None:
            return
        title = web_view.get_title() or "New Tab"
        page.set_title(title)
        page.set_tooltip(title)

    def _tab_index(self, page):
        """Position of ``page`` in the tab view, or -1 when it is gone."""
        tab_view = getattr(self, "browser_tab_view", None)
        if tab_view is None or page is None:
            return -1
        try:
            for i in range(tab_view.get_n_pages()):
                if tab_view.get_nth_page(i) is page:
                    return i
        except Exception:
            pass
        return -1

    def _seed_browser_tab(self):
        """Create the first tab once the project's browser profile is known."""
        tab_view = getattr(self, "browser_tab_view", None)
        if tab_view is None or tab_view.get_n_pages():
            return None
        profile_name = (getattr(self, "_applied_builtin_profile", None)
                        or self.builtin_profile_name())
        page = self.create_browser_tab(
            "https://duckduckgo.com", profile_name=profile_name)
        if page is None or self.active_browser_profile_name() != profile_name:
            self._applied_builtin_profile = None
        return page

    def _seed_browser_tab_on_map(self, *_args):
        """Warm the browser as the editor appears, before it is opened.

        The editor is built before the startup project manager chooses a
        project.  Seeding on the first map means the project profile is already
        loaded, and the panel opens with a usable tab instead of an empty shell.
        """
        self._seed_browser_tab()

    def _ensure_browser_tab(self):
        """Recreate the tab view when its last page disappears.

        The browser panel is a workspace, never an empty shell: tab closures
        from the UI, the built-in driver, profile maintenance, or the AI tools
        all share the same invariant.  Profile rebuilds that deliberately
        remove their old pages are allowed a transient empty state while the
        replacement pages are being prepared.
        """
        tab_view = getattr(self, "browser_tab_view", None)
        if (tab_view is None or getattr(self, "_shutting_down", False)
                or getattr(self, "_recreating_browser_tabs", False)):
            return False
        try:
            if tab_view.get_n_pages():
                return False
        except Exception:
            return False
        profile_name = (getattr(self, "_applied_builtin_profile", None)
                        or self.builtin_profile_name())
        return self.create_browser_tab(
            "https://duckduckgo.com", profile_name=profile_name) is not None

    def on_browser_page_count_changed(self, tab_view, _pspec):
        """Schedule recovery when the tab view becomes empty.

        Deferred to idle so libadwaita has finished detaching the closing page
        before a replacement is appended.
        """
        try:
            empty = tab_view is not None and tab_view.get_n_pages() == 0
        except Exception:
            empty = False
        if empty:
            GLib.idle_add(self._ensure_browser_tab)

    def _report_profile_error(self, profile_name, exc):
        """Make a failed profile open visible instead of silently using Default."""
        message = (f"Could not open the built-in profile '{profile_name}': {exc}")
        print(message)
        try:
            self.log_browser_message(message)
        except Exception:
            pass
        try:
            self.toast_overlay.add_toast(Adw.Toast.new(message))
        except Exception:
            pass

    def on_webview2_new_window(self, host, uri):
        """Open WebView2 ``window.open``/target=_blank requests as tabs."""
        GLib.idle_add(self._open_webview2_new_window, host, str(uri or ""))

    def _open_webview2_new_window(self, host, uri):
        profile_name = getattr(host, "_ws_profile_name", None)
        try:
            self.create_browser_tab(
                uri or "about:blank", select=True,
                profile_name=profile_name)
        except Exception as exc:
            message = f"Could not open the requested browser window: {exc}"
            print(message)
            try:
                self.log_browser_message(message)
            except Exception:
                pass
        return False

    def on_webview2_process_failed(self, _host, kind):
        names = {
            0: "browser process exited",
            1: "render process exited",
            2: "render process unresponsive",
            3: "frame render process exited",
            4: "utility process exited",
            5: "sandbox helper process exited",
            6: "GPU process exited",
            7: "PPAPI plugin process exited",
            8: "PPAPI broker process exited",
        }
        message = "WebView2 process failure: %s" % (
            names.get(int(kind), "unknown (%s)" % (kind,)))
        print(message)
        try:
            self.log_browser_message(message)
        except Exception:
            pass
        try:
            self.toast_overlay.add_toast(Adw.Toast.new(message))
        except Exception:
            pass

    def on_webview2_permission_requested(self, _host, uri, kind):
        try:
            self.log_browser_message(
                "WebView2 permission request (%s) from %s" % (kind, uri))
        except Exception:
            pass

    def create_browser_webview(self, profile_name=None):
        """A WebKit view bound to exactly one built-in profile's session.

        There is deliberately no fallback to WebKit's shared default session:
        a failed profile must be visible as an error, never silently browse
        with another profile's cookies.
        """
        from gi.repository import WebKit
        from webstudio.browser import profiles
        from webstudio.browser.ui.session import network_session

        name = profiles.sanitize_profile_name(
            profile_name or self.builtin_profile_name())
        session = network_session(name)
        view = WebKit.WebView(network_session=session)

        actual = view.get_network_session()
        if actual is not session:
            raise profiles.ProfileSessionError(
                "WebKit ignored the requested network session for "
                f"profile '{name}'.")
        data_dir, _cache_dir = profiles.profile_dirs(name)
        try:
            base_dir = actual.get_website_data_manager().get_base_data_directory()
        except Exception:
            base_dir = None
        if base_dir and os.path.realpath(base_dir) != os.path.realpath(data_dir):
            raise profiles.ProfileSessionError(
                f"Profile '{name}' opened with the wrong data directory: "
                f"{base_dir} (expected {data_dir}).")

        view._ws_profile_name = name
        view._ws_profile_session = session
        view._ws_profile_data_dir = data_dir
        return view

    def create_browser_tab(self, url=None, select=True, profile_name=None,
                           record_open=False):
        """Open a new browser tab and return its Adw.TabPage.

        ``profile_name`` is explicit so a profile switch cannot accidentally
        read a config value that changed in the meantime.  ``record_open`` is
        only set by the user-facing new-tab button.
        """
        if not hasattr(self, "browser_tab_view"):
            return None

        from webstudio.browser.backends import (
            CEF2GTK, WEBKIT, select_backend, unavailable_message,
        )
        backend = select_backend()

        if backend.name == WEBKIT and backend.available:
            try:
                child = self.create_browser_webview(profile_name)
            except Exception as exc:
                self._report_profile_error(
                    profile_name or self.builtin_profile_name(), exc)
                return None
            child.set_vexpand(True)
            child.set_hexpand(True)
            try:
                child.get_settings().set_enable_developer_extras(True)
            except Exception:
                pass
            child.connect("notify::uri", self.on_web_uri_changed)
            child.connect("notify::title", self.on_web_title_changed)
            child.connect("load-changed", self.on_web_load_changed)
            content_manager = None
            try:
                content_manager = child.get_user_content_manager()
                content_manager.register_script_message_handler("xpathHandler")
                content_manager.connect(
                    "script-message-received::xpathHandler", self.on_xpath_received)
                content_manager.register_script_message_handler("recorderHandler")
                content_manager.connect(
                    "script-message-received::recorderHandler",
                    self.on_recorded_event_received)
            except Exception as exc:
                print(f"Could not register browser script handlers: {exc}")
            if content_manager is not None:
                try:
                    # User scripts are the only WebKit hook that reaches every
                    # frame.  evaluate_javascript() only touches the top
                    # document, which is why iframe contents used to be
                    # invisible to the recorder and eyedropper.
                    from gi.repository import WebKit
                    frame_script = WebKit.UserScript.new(
                        FRAME_SCRIPT,
                        WebKit.UserContentInjectedFrames.ALL_FRAMES,
                        WebKit.UserScriptInjectionTime.END,
                        None,
                        None,
                    )
                    content_manager.add_script(frame_script)
                    child._ws_frame_script = frame_script
                    # Network idle tracking has to start before page scripts
                    # issue their first fetch/XHR request.
                    network_script = WebKit.UserScript.new(
                        NETWORK_IDLE_SCRIPT,
                        WebKit.UserContentInjectedFrames.ALL_FRAMES,
                        WebKit.UserScriptInjectionTime.START,
                        None,
                        None,
                    )
                    content_manager.add_script(network_script)
                    child._ws_network_script = network_script
                except Exception as exc:
                    print(f"Could not install browser frame hooks: {exc}")
        elif backend.name == CEF2GTK and backend.available:
            from webstudio.browser import profiles
            name = profiles.sanitize_profile_name(
                profile_name or self.builtin_profile_name())
            from webstudio.browser.cef2gtk.host import Cef2GtkHost
            child = Cef2GtkHost(profile_name=name)
            handler_label = "CEF"
            child._ws_profile_name = name
            child.set_vexpand(True)
            child.set_hexpand(True)
            try:
                child.get_settings().set_enable_developer_extras(True)
            except Exception:
                pass
            child.connect("notify::uri", self.on_web_uri_changed)
            child.connect("notify::title", self.on_web_title_changed)
            child.connect("load-changed", self.on_web_load_changed)
            child.connect("new-window-requested", self.on_webview2_new_window)
            child.connect("process-failed", self.on_webview2_process_failed)
            child.connect("permission-requested",
                          self.on_webview2_permission_requested)
            try:
                child.set_script_message_handler(
                    "recorderHandler",
                    lambda payload: self.on_recorded_event_received(None, payload))
                child.set_script_message_handler(
                    "xpathHandler",
                    lambda payload: self.on_xpath_received(None, payload))
            except Exception as exc:
                print(f"Could not register {handler_label} script handlers: {exc}")
        else:
            child = Gtk.Label(label=unavailable_message(backend))
            child.set_justify(Gtk.Justification.CENTER)
            child.set_wrap(True)
            child.set_vexpand(True)
            child.set_valign(Gtk.Align.CENTER)

        # Appending the first page selects it automatically.  Mark the event
        # as code-driven so it is never recorded as a user tab switch.
        self._mark_tab_event_from_code()
        page = self.browser_tab_view.append(child)
        page.set_title("New Tab")
        page.set_tooltip("New Tab")
        if getattr(child, "_ws_profile_name", None):
            page._ws_profile_name = child._ws_profile_name

        if url and backend.available:
            child.load_uri(url)

        if select:
            self.browser_tab_view.set_selected_page(page)
            self.sync_browser_active_view()

        if record_open:
            self._record_tab_action(
                {"name": "Open_New_Tab", "children": None, "collapsed": False},
                "Recorded new tab")

        return page

    def sync_browser_active_view(self):
        """Point `self.web_view` at the selected tab and refresh the chrome."""
        tab_view = getattr(self, "browser_tab_view", None)
        page = tab_view.get_selected_page() if tab_view is not None else None
        child = page.get_child() if page is not None else None

        # A tab is only usable for recording/injection if it is a WebKit view.
        self.web_view = child if (child is not None and hasattr(child, "load_uri")) else None

        if self.web_view is not None:
            uri = self.web_view.get_uri()
            if uri:
                self.url_entry.set_text(uri)
        self._sync_browser_native_visibility()
        self.update_browser_nav_buttons()

    def _sync_browser_native_visibility(self):
        """Keep native WebView2 children aligned with GTK's visible tab.

        A WebView2 controller is a Win32 child, so GTK hiding the selected
        page's widget does not automatically hide the native page.  Background
        tabs and the tab overview are the two places where GTK deliberately
        draws over a page; both must hide the child host too.
        """
        tab_view = getattr(self, "browser_tab_view", None)
        if tab_view is None:
            return
        try:
            selected_page = tab_view.get_selected_page()
        except Exception:
            selected_page = None
        overview = getattr(self, "browser_overview", None)
        try:
            overview_open = bool(overview.get_open()) if overview else False
        except Exception:
            overview_open = False
        try:
            n_pages = tab_view.get_n_pages()
        except Exception:
            n_pages = 0
        for i in range(n_pages):
            try:
                page = tab_view.get_nth_page(i)
                child = page.get_child() if page is not None else None
            except Exception:
                continue
            if child is None:
                continue
            set_active = getattr(child, "set_active", None)
            if callable(set_active):
                try:
                    set_active(page is selected_page)
                except Exception:
                    pass
            set_obscured = getattr(child, "set_obscured", None)
            if callable(set_obscured):
                try:
                    set_obscured(overview_open)
                except Exception:
                    pass

    def on_browser_overview_toggled(self, overview, _pspec):
        """Hide the native page while the overview grid is drawn over it."""
        self._sync_browser_native_visibility()

    def update_browser_nav_buttons(self):
        web_view = getattr(self, "web_view", None)
        if hasattr(self, "back_btn"):
            self.back_btn.set_sensitive(bool(web_view is not None and web_view.can_go_back()))
        if hasattr(self, "forward_btn"):
            self.forward_btn.set_sensitive(bool(web_view is not None and web_view.can_go_forward()))

    def on_browser_tab_selected(self, tab_view, pspec):
        old_view = getattr(self, "web_view", None)
        self.sync_browser_active_view()
        if old_view is not None and old_view is not self.web_view:
            # A background tab must never keep recording or highlighting.
            # Do not flush here: its pending type event would arrive after the
            # Switch_Tab action and be attributed to the new tab.
            self._send_browser_capture_mode(
                old_view, False, False, flush=False)
        if not getattr(self, "_tab_event_from_code", False):
            page = tab_view.get_selected_page()
            index = self._tab_index(page)
            if index >= 0:
                self._record_tab_action(
                    {"name": "Switch_Tab", "index": str(index),
                     "children": None, "collapsed": False},
                    f"Recorded switch to tab {index}")
        if (getattr(self, "is_recording", False)
                or getattr(self, "eyedropper_active", False)):
            self._apply_browser_capture_mode()

    def on_browser_tab_close_page(self, tab_view, page):
        active_page = tab_view.get_selected_page()
        index = self._tab_index(page)
        if self._can_record_tab_action() and index >= 0:
            # Close_Tab always closes the active tab, so a non-active close is
            # recorded as a switch followed by the close.
            if page is not active_page:
                self._record_tab_action(
                    {"name": "Switch_Tab", "index": str(index),
                     "children": None, "collapsed": False},
                    f"Recorded switch to tab {index}")
            self._record_tab_action(
                {"name": "Close_Tab", "children": None, "collapsed": False},
                "Recorded close tab")

        # The close selects an adjacent page; that is part of the close, not a
        # user tab switch.
        self._mark_tab_event_from_code()
        tab_view.close_page_finish(page, True)
        # Most closes leave another page selected, but the last one is
        # replaced immediately so the panel is never shown with zero tabs.
        self._ensure_browser_tab()
        return True

    def on_browser_overview_create_tab(self, overview):
        self.create_browser_tab("https://duckduckgo.com", record_open=True)

    def on_browser_overview_clicked(self, button):
        overview = getattr(self, "browser_overview", None)
        if overview is None:
            return
        overview.set_open(not overview.get_open())

    def _track_browser_inspector(self, inspector):
        """Connect once to the signals that control where the inspector lives."""
        if inspector is None:
            return
        tracked = getattr(self, "_tracked_browser_inspectors", None)
        if tracked is None:
            tracked = set()
            self._tracked_browser_inspectors = tracked
        try:
            if inspector in tracked:
                return
            tracked.add(inspector)
            inspector.connect("attach", self._on_browser_inspector_attach)
            inspector.connect("detach", self._on_browser_inspector_detach)
            inspector.connect(
                "open-window", self._on_browser_inspector_open_window)
            inspector.connect("closed", self._on_browser_inspector_closed)
        except Exception:
            pass

    def _on_browser_inspector_attach(self, inspector):
        if getattr(inspector, "uses_native_window", False):
            self._hide_browser_devtools()
            return True
        self._schedule_browser_inspector_embed(inspector)
        return True

    def _on_browser_inspector_detach(self, inspector):
        if getattr(inspector, "uses_native_window", False):
            self._hide_browser_devtools()
            return True
        self._schedule_browser_inspector_embed(inspector)
        return True

    def _on_browser_inspector_open_window(self, inspector):
        # WebKit's separate inspector window is suppressed and the view is
        # docked in the browser panel.  WebView2 has no dockable view, so its
        # native window is left alone.
        if getattr(inspector, "uses_native_window", False):
            self._hide_browser_devtools()
            return True
        self._schedule_browser_inspector_embed(inspector)
        return True

    def _on_browser_inspector_closed(self, inspector):
        if inspector is not getattr(self, "_devtools_inspector", None):
            return
        self._cancel_browser_inspector_embed()
        view = getattr(self, "_devtools_view", None)
        self._devtools_view = None
        if view is not None:
            parent = view.get_parent()
            if parent is not None:
                try:
                    parent.remove(view)
                except Exception:
                    try:
                        view.unparent()
                    except Exception:
                        pass
        self._devtools_inspector = None
        self._devtools_open = False
        self._hide_browser_devtools()
        self._sync_browser_devtools_button()

    def _embed_browser_inspector(self, inspector):
        """Put the inspector view in the browser pane at any window size."""
        if not getattr(self, "_devtools_open", False):
            return False
        if inspector is not getattr(self, "_devtools_inspector", None):
            return False
        if getattr(inspector, "uses_native_window", False):
            # WebView2 opens DevTools in its own native window; there is no
            # widget to dock in the browser pane.
            self._hide_browser_devtools()
            return False
        container = getattr(self, "browser_devtools_container", None)
        pane = getattr(self, "browser_devtools_pane", None)
        if container is None or pane is None:
            return False
        try:
            view = inspector.get_web_view()
        except Exception:
            view = None
        if view is None:
            return True
        try:
            child = container.get_first_child()
            while child is not None:
                next_child = child.get_next_sibling()
                if child is not view:
                    container.remove(child)
                child = next_child
            if view.get_parent() is not container:
                if view.get_parent() is not None:
                    view.unparent()
                container.append(view)
            view.set_hexpand(True)
            view.set_vexpand(True)
            view.set_visible(True)
            self._devtools_view = view
            self._show_browser_devtools_pane()
        except Exception as exc:
            print(f"Error embedding developer tools: {exc}")
        return False

    def _schedule_browser_inspector_embed(self, inspector):
        self._cancel_browser_inspector_embed()
        if self._embed_browser_inspector(inspector):
            self._devtools_embed_source = GLib.timeout_add(
                50, self._poll_browser_inspector_embed, inspector)

    def _poll_browser_inspector_embed(self, inspector):
        self._devtools_embed_source = None
        if (not getattr(self, "_devtools_open", False)
                or inspector is not getattr(
                    self, "_devtools_inspector", None)):
            return False
        if self._embed_browser_inspector(inspector):
            self._devtools_embed_source = GLib.timeout_add(
                50, self._poll_browser_inspector_embed, inspector)
        return False

    def _cancel_browser_inspector_embed(self):
        source = getattr(self, "_devtools_embed_source", None)
        if source is not None:
            try:
                GLib.source_remove(source)
            except Exception:
                pass
            self._devtools_embed_source = None

    def _show_browser_devtools_pane(self):
        pane = getattr(self, "browser_devtools_pane", None)
        container = getattr(self, "browser_devtools_container", None)
        if pane is None or container is None:
            return
        if pane.get_end_child() is not container:
            try:
                pane.set_end_child(container)
            except Exception:
                pass
        if not getattr(self, "_devtools_pane_position_handler", None):
            self._devtools_pane_position_handler = pane.connect(
                "notify::position", self._on_browser_devtools_pane_moved)
        self._cancel_browser_devtools_position()
        self._position_browser_devtools_pane()
        container.set_visible(True)

    def _position_browser_devtools_pane(self):
        self._devtools_pane_position_source = None
        pane = getattr(self, "browser_devtools_pane", None)
        container = getattr(self, "browser_devtools_container", None)
        if pane is None or container is None:
            return False
        if pane.get_end_child() is not container:
            return False
        height = pane.get_height()
        if height <= 0:
            self._devtools_pane_position_source = GLib.timeout_add(
                50, self._position_browser_devtools_pane)
            return False
        minimum = 200
        desired = max(minimum, getattr(self, "_devtools_pane_size", minimum))
        size = min(desired, max(minimum, height - 120))
        pane.set_position(max(0, height - size))
        return False

    def _on_browser_devtools_pane_moved(self, pane, _pspec):
        container = getattr(self, "browser_devtools_container", None)
        if container is None or not container.get_visible():
            return
        if pane.get_end_child() is not container:
            return
        height = pane.get_height()
        if height <= 0:
            return
        size = height - pane.get_position()
        if size > 0:
            self._devtools_pane_size = max(200, size)

    def _cancel_browser_devtools_position(self):
        source = getattr(self, "_devtools_pane_position_source", None)
        if source is not None:
            try:
                GLib.source_remove(source)
            except Exception:
                pass
            self._devtools_pane_position_source = None

    def _hide_browser_devtools(self):
        self._cancel_browser_devtools_position()
        pane = getattr(self, "browser_devtools_pane", None)
        container = getattr(self, "browser_devtools_container", None)
        if pane is None or container is None:
            return
        height = pane.get_height()
        if height > 0:
            size = height - pane.get_position()
            if size > 0:
                self._devtools_pane_size = max(200, size)
        container.set_visible(False)

    def _sync_browser_devtools_button(self):
        button = getattr(self, "browser_devtools_btn", None)
        if button is None:
            return
        opened = bool(getattr(self, "_devtools_open", False))
        try:
            button.set_active(opened)
        except Exception:
            pass
        button.set_tooltip_text(
            "Close Developer Tools (Web Inspector)" if opened
            else "Open Developer Tools (Web Inspector)")

    def _open_browser_devtools(self, inspector):
        self._track_browser_inspector(inspector)
        self._devtools_inspector = inspector
        self._devtools_open = True
        self._sync_browser_devtools_button()
        try:
            inspector.show()
        except Exception as exc:
            self._devtools_open = False
            self._devtools_inspector = None
            self._sync_browser_devtools_button()
            print(f"Error opening developer tools: {exc}")
            return
        if getattr(inspector, "uses_native_window", False):
            self._hide_browser_devtools()
        else:
            self._schedule_browser_inspector_embed(inspector)
        self.log_browser_message("Opened developer tools (Web Inspector)")

    def _close_browser_devtools(self):
        inspector = getattr(self, "_devtools_inspector", None)
        self._cancel_browser_inspector_embed()
        self._devtools_open = False
        self._sync_browser_devtools_button()
        self._hide_browser_devtools()
        if inspector is None:
            return
        try:
            inspector.close()
        except Exception as exc:
            print(f"Error closing developer tools: {exc}")
            return
        self.log_browser_message("Closed developer tools (Web Inspector)")

    def on_browser_devtools_clicked(self, button):
        web_view = getattr(self, "web_view", None)
        if web_view is None or not hasattr(web_view, "get_inspector"):
            try:
                button.set_active(False)
            except Exception:
                pass
            toast = Adw.Toast.new(
                "Developer Tools are only available in the embedded browser.")
            self.toast_overlay.add_toast(toast)
            return
        try:
            inspector = web_view.get_inspector()
        except Exception as exc:
            try:
                button.set_active(False)
            except Exception:
                pass
            print(f"Error opening developer tools: {exc}")
            return
        if inspector is None:
            try:
                button.set_active(False)
            except Exception:
                pass
            return
        opened = bool(getattr(self, "_devtools_open", False))
        if opened and inspector is getattr(
                self, "_devtools_inspector", None):
            self._close_browser_devtools()
            return
        if opened:
            self._close_browser_devtools()
        self._open_browser_devtools(inspector)
