# -*- coding: utf-8 -*-
"""Embedded browser tabs, their web views and navigation state."""

import os

from gi.repository import Gtk, Adw, GLib

from isoxya.browser.session_state import (
    DEFAULT_BROWSER_PAGE, empty_browser_session, normalize_browser_page,
    normalize_browser_session, restore_browser_session,
)
from isoxya.ui.browser.frame_scripts import FRAME_SCRIPT, NETWORK_IDLE_SCRIPT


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
        """Create the project's tabs once its browser profile is known."""
        tab_view = getattr(self, "browser_tab_view", None)
        if tab_view is None or tab_view.get_n_pages():
            return None
        profile_name = (getattr(self, "_applied_builtin_profile", None)
                        or self.builtin_profile_name())
        self._restore_browser_session(getattr(self, "browser_session", None))
        try:
            page = tab_view.get_selected_page()
        except Exception:
            page = None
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
            DEFAULT_BROWSER_PAGE, profile_name=profile_name) is not None

    BROWSER_SESSION_SAVE_MS = 600

    def current_browser_session(self):
        """The open tabs' URLs and the selected tab index.

        Incognito tabs deliberately report no session so private browsing is
        never written into a project file.
        """
        tab_view = getattr(self, "browser_tab_view", None)
        session = empty_browser_session()
        if tab_view is None:
            return session
        try:
            selected = tab_view.get_selected_page()
            count = tab_view.get_n_pages()
        except Exception:
            return session
        tabs = []
        selected_index = 0
        for index in range(count):
            try:
                page = tab_view.get_nth_page(index)
            except Exception:
                continue
            view = page.get_child() if page is not None else None
            if view is None:
                continue
            profile_name = getattr(view, "_ws_profile_name", None)
            if profile_name:
                try:
                    from isoxya.browser import profiles
                    if profiles.is_incognito(profile_name):
                        return empty_browser_session()
                except Exception:
                    pass
            try:
                uri = view.get_uri()
            except Exception:
                uri = None
            # A restored tab can report about:blank until its saved URL
            # commits.  Keep the saved URL during that short window so a URI
            # signal cannot overwrite the session with a blank page.
            restored_url = getattr(view, "_ws_restored_url", None)
            if restored_url and (not uri
                                 or str(uri).strip().lower() == "about:blank"):
                uri = restored_url
            page_url = normalize_browser_page(uri)
            if not page_url:
                continue
            if selected is not None and page is selected:
                selected_index = len(tabs)
            tabs.append(page_url)
        return normalize_browser_session(
            {"tabs": tabs, "selected": selected_index})

    def sync_browser_session_state(self):
        """Copy the open tab URLs into the project's saved value."""
        if (getattr(self, "is_running", False)
                or getattr(self, "_shutting_down", False)
                or getattr(self, "_recreating_browser_tabs", False)
                or getattr(self, "_switching_builtin_profile", False)):
            return normalize_browser_session(
                getattr(self, "browser_session", None))
        session = self.current_browser_session()
        if session["tabs"]:
            self.browser_session = session
        return normalize_browser_session(
            getattr(self, "browser_session", None))

    def _remember_browser_session(self):
        """Record the tab list after the user opens, closes, or changes one."""
        if (getattr(self, "is_running", False)
                or getattr(self, "_recreating_browser_tabs", False)
                or getattr(self, "_switching_builtin_profile", False)
                or getattr(self, "_restoring_browser_session", False)):
            return False
        session = self.current_browser_session()
        if not session["tabs"]:
            return False
        stored = normalize_browser_session(
            getattr(self, "browser_session", None))
        if session == stored:
            return False
        self.browser_session = session
        self._browser_session_save_dirty = True
        self._schedule_browser_session_save()
        return True

    def _schedule_browser_session_save(self):
        if not getattr(self, "state_file_path", None):
            return False
        if (getattr(self, "is_running", False)
                or getattr(self, "ai_busy", False)):
            return False
        self._cancel_browser_session_save()
        self._browser_session_save_source = GLib.timeout_add(
            self.BROWSER_SESSION_SAVE_MS, self._save_browser_session_state)
        return True

    def _cancel_browser_session_save(self):
        source = getattr(self, "_browser_session_save_source", None)
        if source is not None:
            try:
                GLib.source_remove(source)
            except Exception:
                pass
            self._browser_session_save_source = None

    def _save_browser_session_state(self):
        """Persist tab changes without touching unsaved edits.

        Browsing is workspace state, not an edit, so it must never commit
        unrelated pending changes.  When the project is clean the archive is
        rewritten in the background with the new URLs; when it is dirty the
        next ordinary save carries them too.
        """
        self._browser_session_save_source = None
        if (not getattr(self, "_browser_session_save_dirty", False)
                or not getattr(self, "state_file_path", None)
                or getattr(self, "is_running", False)
                or getattr(self, "ai_busy", False)
                or getattr(self, "_shutting_down", False)
                or getattr(self, "_recreating_browser_tabs", False)
                or getattr(self, "_switching_builtin_profile", False)):
            return False
        if getattr(self, "has_unsaved_changes", False):
            return False
        self._browser_session_save_dirty = False
        starter = getattr(self, "_start_background_save", None)
        if callable(starter):
            return bool(starter())
        save = getattr(self, "save_app_state", None)
        if callable(save):
            return bool(save())
        return False

    def _flush_browser_session_save(self):
        """Write a pending tab change before switching or closing."""
        self._cancel_browser_session_save()
        if (not getattr(self, "state_file_path", None)
                or getattr(self, "is_running", False)
                or getattr(self, "ai_busy", False)
                or getattr(self, "_recreating_browser_tabs", False)
                or getattr(self, "_switching_builtin_profile", False)):
            return False
        if getattr(self, "has_unsaved_changes", False):
            return False
        if not (getattr(self, "_browser_session_save_dirty", False)
                or getattr(self, "_save_in_flight", False)):
            return False
        self.sync_browser_session_state()
        self._browser_session_save_dirty = False
        save = getattr(self, "save_app_state", None)
        return bool(save()) if callable(save) else False

    def _restore_browser_session(self, session=None):
        """Replace the tab strip with the project's saved tabs."""
        wanted = restore_browser_session(
            getattr(self, "browser_session", None)
            if session is None else session)
        self.browser_session = wanted
        tab_view = getattr(self, "browser_tab_view", None)
        if tab_view is None:
            return False
        existing = []
        try:
            existing = [tab_view.get_nth_page(i)
                        for i in range(tab_view.get_n_pages())]
        except Exception:
            existing = []
        if existing and self.current_browser_session() == wanted:
            return False
        profile_name = (getattr(self, "_applied_builtin_profile", None)
                        or self.builtin_profile_name())
        mark_code = getattr(self, "_mark_tab_event_from_code", None)
        new_pages = []
        self._restoring_browser_session = True
        try:
            # Build the saved tabs first.  If the profile cannot open them,
            # the tabs that are already on screen must stay usable.
            for url in wanted["tabs"]:
                page = self.create_browser_tab(
                    url, select=False, profile_name=profile_name)
                if page is None:
                    raise RuntimeError("the saved tab could not be created")
                view = page.get_child()
                if view is not None:
                    view._ws_restored_url = url
                new_pages.append(page)
        except Exception as exc:
            self._recreating_browser_tabs = True
            try:
                for page in new_pages:
                    if self._tab_index(page) >= 0:
                        try:
                            tab_view.close_page(page)
                        except Exception:
                            pass
            finally:
                self._restoring_browser_session = False
                self._recreating_browser_tabs = False
            print(f"Could not restore the project's browser tabs: {exc}")
            return False

        try:
            self._recreating_browser_tabs = True
            try:
                if callable(mark_code):
                    mark_code()
                for page in existing:
                    try:
                        tab_view.close_page(page)
                    except Exception:
                        pass
            finally:
                self._recreating_browser_tabs = False
            remaining = [page for page in existing
                         if self._tab_index(page) >= 0]
            if remaining:
                # Never leave the outgoing project's tabs beside the incoming
                # ones; that would mix two workspaces in one strip.
                self._recreating_browser_tabs = True
                try:
                    for page in new_pages:
                        if self._tab_index(page) >= 0:
                            try:
                                tab_view.close_page(page)
                            except Exception:
                                pass
                finally:
                    self._recreating_browser_tabs = False
                return False
            selected = min(wanted["selected"], len(new_pages) - 1)
            if callable(mark_code):
                mark_code()
            tab_view.set_selected_page(new_pages[selected])
            self.sync_browser_active_view()
            return True
        finally:
            self._restoring_browser_session = False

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
        else:
            GLib.idle_add(self._remember_browser_session)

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

    def on_cdp_new_window(self, host, uri):
        """Open CDP ``window.open``/target=_blank requests as tabs."""
        GLib.idle_add(self._open_cdp_new_window, host, str(uri or ""))

    def _open_cdp_new_window(self, host, uri):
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

    def on_cdp_process_failed(self, _host, kind):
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
        message = "CDP process failure: %s" % (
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

    def on_cdp_permission_requested(self, _host, uri, kind):
        try:
            self.log_browser_message(
                "CDP permission request (%s) from %s" % (kind, uri))
        except Exception:
            pass

    def create_browser_webview(self, profile_name=None):
        """A WebKit view bound to exactly one built-in profile's session.

        There is deliberately no fallback to WebKit's shared default session:
        a failed profile must be visible as an error, never silently browse
        with another profile's cookies.
        """
        from gi.repository import WebKit
        from isoxya.browser import profiles
        from isoxya.ui.browser.session import network_session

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

        from isoxya.browser.backends import (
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
                content_manager.register_script_message_handler(
                    "coordinateHandler")
                content_manager.connect(
                    "script-message-received::coordinateHandler",
                    self.on_coordinate_received)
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
            from isoxya.browser import profiles
            name = profiles.sanitize_profile_name(
                profile_name or self.builtin_profile_name())
            from isoxya.browser.cef2gtk.host import Cef2GtkHost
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
            child.connect("new-window-requested", self.on_cdp_new_window)
            child.connect("process-failed", self.on_cdp_process_failed)
            child.connect("permission-requested",
                          self.on_cdp_permission_requested)
            try:
                child.set_script_message_handler(
                    "recorderHandler",
                    lambda payload: self.on_recorded_event_received(None, payload))
                child.set_script_message_handler(
                    "xpathHandler",
                    lambda payload: self.on_xpath_received(None, payload))
                child.set_script_message_handler(
                    "coordinateHandler",
                    lambda payload: self.on_coordinate_received(None, payload))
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

        if getattr(self, "_apply_browser_viewport_to_view", None):
            self._apply_browser_viewport_to_view(child)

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
        """Keep native CDP children aligned with GTK's visible tab.

        A browser host is a Win32 child, so GTK hiding the selected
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
        self._remember_browser_session()
        if (getattr(self, "is_recording", False)
                or getattr(self, "eyedropper_active", False)
                or getattr(self, "coordinate_picker_active", False)):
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
