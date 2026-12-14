# -*- coding: utf-8 -*-
"""Browser profile snapshots, switching and cleanup for the panel."""

import time

from gi.repository import GLib

from isoxya.app.helpers import start_daemon_thread


class BrowserProfilesMixin:
    def _schedule_profile_autosave(self):
        """Debounce a built-in profile snapshot after manual browsing."""
        pending = getattr(self, "_profile_autosave_id", None)
        if pending is not None:
            try:
                GLib.source_remove(pending)
            except Exception:
                pass
        # A short quiet period lets a burst of redirects settle into one write.
        self._profile_autosave_id = GLib.timeout_add(4000, self._run_profile_autosave)

    def _run_profile_autosave(self):
        self._profile_autosave_id = None
        if self.is_running:
            return False
        try:
            from isoxya.browser import profiles
            name = (self.active_browser_profile_name()
                    or self.builtin_profile_name())
            if profiles.is_incognito(name):
                return False
            profiles.mark_dirty(name, profiles.BUILTIN_TOKEN)
        except Exception as exc:
            print(f"Could not mark the browser profile dirty: {exc}")
            return False
        self._sync_profiles()
        return False

    def _set_profile_saving_status(self, saving):
        """Say why the window is still open while a snapshot finishes."""
        text = ("Saving browser profile…" if saving
                else "Page load complete")
        set_status = getattr(self, "_set_browser_status_text", None)
        if callable(set_status):
            set_status(text)

    def _sync_profiles(self):
        """Write mutated browser profiles on a worker thread.

        Zipping a profile takes seconds and doing it on the GTK main loop is
        what made browsing stutter and quitting look hung.  Only one snapshot
        runs at a time; a request that arrives meanwhile is coalesced and
        repeated once it finishes, so the last state always reaches the disk.
        """
        if getattr(self, "_profile_sync_running", False):
            self._profile_sync_again = True
            return
        self._profile_sync_running = True
        self._profile_sync_again = False
        start_daemon_thread(
            self._sync_profiles_worker, name="isoxya-profile-sync")

    def _sync_profiles_worker(self):
        try:
            from isoxya.browser import profiles
            profiles.sync_dirty_profiles(include_builtin_sessions=True)
            error = None
        except Exception as exc:
            error = exc
        GLib.idle_add(self._sync_profiles_finished, error)

    def _sync_profiles_finished(self, error):
        """Back on the main loop: start the coalesced write or report done."""
        self._profile_sync_running = False
        if error is not None:
            print(f"Could not write browser profiles: {error}")
        if self._profile_sync_again:
            self._profile_sync_again = False
            self._sync_profiles()
            return False
        callbacks, self._profile_sync_callbacks = self._profile_sync_callbacks, []
        for callback in callbacks:
            try:
                callback(error)
            except Exception as exc:
                print(f"Profile snapshot callback failed: {exc}")
        return False

    def _sync_profiles_then(self, callback):
        """Snapshot the profiles, then call ``callback`` on the main loop.

        The callback runs only after the last write has landed, so a caller
        that must not continue before the profiles are safe (closing the
        window) can wait for it without blocking the UI.
        """
        self._profile_sync_callbacks.append(callback)
        self._sync_profiles()

    def _wait_for_profile_sync(self, timeout=20.0):
        """Wait for an in-flight snapshot before its files are deleted.

        Only reached when a profile is cleared while a snapshot is running.
        The wait is bounded so a stuck write cannot hang the window forever.
        """
        deadline = time.monotonic() + timeout
        while (getattr(self, "_profile_sync_running", False)
               and time.monotonic() < deadline):
            time.sleep(0.02)
        return not getattr(self, "_profile_sync_running", False)

    def builtin_profile_name(self):
        """Name of the built-in browser profile selected in the settings."""
        cfg = getattr(self, "webdriver_config", None) or {}
        try:
            from isoxya.browser.profiles import DEFAULT_PROFILE
        except Exception:
            DEFAULT_PROFILE = "Default"
        return cfg.get("builtin_profile") or DEFAULT_PROFILE

    def active_browser_profile_name(self):
        """Profile actually attached to the selected tab, or None."""
        tab_view = getattr(self, "browser_tab_view", None)
        if tab_view is None:
            return None
        try:
            page = tab_view.get_selected_page()
        except Exception:
            return None
        view = page.get_child() if page is not None else None
        return getattr(view, "_ws_profile_name", None)

    def _reset_incognito_profile(self, recreate=True):
        """Discard the temporary profile and start a fresh browser session.

        The temporary profile is never saved, so its data has to be gone at
        session, run-start and run-end boundaries.  Live WebViews keep their
        old NetworkSession alive, so they are closed before the directory is
        removed; the next tab gets a brand-new session.
        """
        from isoxya.browser import profiles

        if not profiles.is_incognito(self.builtin_profile_name()):
            return False

        tab_view = getattr(self, "browser_tab_view", None)
        if tab_view is not None:
            pages = [tab_view.get_nth_page(i)
                     for i in range(tab_view.get_n_pages())]
            if pages:
                self._switching_builtin_profile = True
                self._recreating_browser_tabs = True
                try:
                    for page in pages:
                        try:
                            tab_view.close_page(page)
                        except Exception as exc:
                            print("Could not close an Incognito tab: "
                                  f"{exc}")
                finally:
                    self._recreating_browser_tabs = False
                    self._switching_builtin_profile = False
                remaining = [page for page in pages
                             if self._tab_index(page) >= 0]
                if remaining:
                    self._show_error_dialog(
                        "Could Not Reset Incognito Profile",
                        "Some browser tabs could not be closed. Close them "
                        "and try again.")
                    return False
                self.sync_browser_active_view()

        try:
            profiles.reset_incognito()
        except Exception as exc:
            self._show_error_dialog(
                "Could Not Reset Incognito Profile",
                f"The temporary browser session could not be reset:\n{exc}")
            return False

        self._applied_builtin_profile = None
        if recreate and not getattr(self, "_shutting_down", False):
            page = self.create_browser_tab(
                "https://duckduckgo.com", select=True,
                profile_name=profiles.INCOGNITO_PROFILE)
            if (page is not None
                    and self.active_browser_profile_name()
                    == profiles.INCOGNITO_PROFILE):
                self._applied_builtin_profile = profiles.INCOGNITO_PROFILE
            try:
                self.refresh_browser_profile_button()
            except Exception as exc:
                print(f"Could not refresh the profile header button: {exc}")
        return True

    def apply_builtin_profile_change(self, profile_name=None):
        """Rebuild every tab on ``profile_name``, preserving URLs and order.

        New tabs are created and verified before the old ones are closed, so
        a profile that cannot be opened leaves the current panel untouched.
        Only a verified active view advances ``_applied_builtin_profile``.
        """
        from isoxya.browser import profiles

        target = profiles.sanitize_profile_name(
            profile_name or self.builtin_profile_name())
        tab_view = getattr(self, "browser_tab_view", None)
        if tab_view is None:
            return False

        old_pages = []
        urls = []
        selected = None
        # During a project switch the tab strip still shows the outgoing
        # project.  Build the incoming project's tabs instead of carrying the
        # old URLs into a different profile, where they could be recorded in
        # the wrong session's history.
        pending = getattr(self, "_pending_browser_session", None)
        if pending is not None:
            from isoxya.browser.session_state import restore_browser_session
            pending = restore_browser_session(pending)
        current = tab_view.get_selected_page()
        for i in range(tab_view.get_n_pages()):
            page = tab_view.get_nth_page(i)
            old_pages.append(page)
            if page is current:
                selected = len(old_pages) - 1
            view = page.get_child() if page is not None else None
            uri = view.get_uri() if view is not None and hasattr(view, "get_uri") else None
            urls.append(uri or "https://duckduckgo.com")

        if pending is not None:
            urls = list(pending["tabs"])
            selected = pending["selected"]

        if not old_pages and pending is None:
            page = self.create_browser_tab(
                "https://duckduckgo.com", select=True, profile_name=target)
            if page is None:
                return False
            self._applied_builtin_profile = target
            self.refresh_browser_profile_button()
            return True

        self._switching_builtin_profile = True
        new_pages = []
        try:
            # Create the replacements first.  The old views stay alive (and
            # usable) until every new view has proved it uses ``target``.
            for url in urls:
                page = self.create_browser_tab(
                    url, select=False, profile_name=target)
                if page is None:
                    raise RuntimeError("the new tab could not be created")
                if pending is not None:
                    view = page.get_child()
                    if view is not None:
                        view._ws_restored_url = url
                new_pages.append(page)
            for page in new_pages:
                view = page.get_child()
                if getattr(view, "_ws_profile_name", None) != target:
                    raise RuntimeError("a new tab was bound to the wrong profile")

            self._recreating_browser_tabs = True
            try:
                for page in old_pages:
                    try:
                        tab_view.close_page(page)
                    except Exception as exc:
                        print(f"Could not close browser tab during profile switch: {exc}")
            finally:
                self._recreating_browser_tabs = False
            remaining = [p for p in old_pages if self._tab_index(p) >= 0]
            if remaining:
                # Never leave tabs from two profiles side by side: that is the
                # exact confusion this rebuild exists to prevent.
                raise RuntimeError(
                    f"{len(remaining)} old tab(s) could not be closed")

            if selected is None or selected >= len(new_pages):
                selected = 0
            target_page = new_pages[selected]
            self._mark_tab_event_from_code()
            tab_view.set_selected_page(target_page)
            self.sync_browser_active_view()
            if self.active_browser_profile_name() != target:
                # One retry is enough; every remaining page is already target.
                tab_view.set_selected_page(new_pages[0])
                self.sync_browser_active_view()
            actual = self.active_browser_profile_name()
            if actual != target:
                print("Profile switch warning: the new tab was not selected; "
                      f"active profile is {actual!r}, expected {target!r}.")

            self._applied_builtin_profile = target
            if profiles.is_incognito(target):
                self.log_browser_message(
                    f"Browser profile: {target} "
                    "(temporary session; data is not saved)")
            else:
                self.log_browser_message(
                    f"Browser profile: {target} "
                    f"(data: {profiles.profile_dirs(target)[0]})")
            self.refresh_browser_profile_button()
            return True
        except Exception as exc:
            print(f"Browser profile switch to '{target}' failed: {exc}")
            # Roll back to the old tabs: close only the candidates we added.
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
            fallback_page = current
            if fallback_page is None or self._tab_index(fallback_page) < 0:
                fallback_page = next(
                    (p for p in old_pages if self._tab_index(p) >= 0), None)
            if fallback_page is not None:
                try:
                    self._mark_tab_event_from_code()
                    tab_view.set_selected_page(fallback_page)
                    self.sync_browser_active_view()
                except Exception:
                    pass
            return False
        finally:
            self._recreating_browser_tabs = False
            self._switching_builtin_profile = False

    def _show_profile_switch_error(self, target, detail):
        self._show_error_dialog(
            "Could Not Switch Browser Profile",
            f"Isoxya could not switch to '{target}'.\n\n{detail}\n\n"
            "The open tabs and the previous profile were kept.")

    def _sync_applied_builtin_profile(self, force=False):
        """Re-home the tabs and refresh the avatar after a profile change.

        A change is needed when the configured profile differs from the last
        applied one, when the active tab disagrees with the configuration, or
        when a caller explicitly forces a rebuild.  Failure restores the
        configured value instead of advancing the applied profile.
        """
        new_profile = self.builtin_profile_name()
        old_profile = getattr(self, "_applied_builtin_profile", None)
        active = self.active_browser_profile_name()

        if getattr(self, "is_running", False):
            self.refresh_browser_profile_button()
            return False

        needs_switch = (force or old_profile != new_profile
                        or (active is not None and active != new_profile))
        if needs_switch:
            # Snapshot the previous profile in the background: zipping it here
            # froze the window for the whole switch.
            self._sync_profiles()
            if not self.apply_builtin_profile_change(new_profile):
                restore = active or old_profile
                cfg = getattr(self, "webdriver_config", None)
                if isinstance(cfg, dict):
                    if restore:
                        cfg["builtin_profile"] = restore
                    else:
                        cfg.pop("builtin_profile", None)
                self._applied_builtin_profile = restore
                try:
                    self.refresh_browser_profile_button()
                except Exception:
                    pass
                self._show_profile_switch_error(
                    new_profile,
                    "The profile's WebKit session could not be opened safely.")
                return False

        self._applied_builtin_profile = new_profile
        try:
            self.refresh_browser_profile_button()
        except Exception as exc:
            print(f"Could not refresh the profile header button: {exc}")
        return True

    def clear_builtin_profile_data(self, name):
        """Clear cookies/site data of a profile and reload it when active."""
        from isoxya.browser import profiles

        name = profiles.sanitize_profile_name(name)
        if getattr(self, "is_running", False):
            self._show_browser_profile_busy()
            return False

        # A pending autosave would race with the deletion and could write the
        # old cookies back over the freshly cleared profile.
        autosave_id = getattr(self, "_profile_autosave_id", None)
        if autosave_id:
            try:
                GLib.source_remove(autosave_id)
            except Exception:
                pass
            self._profile_autosave_id = None
        # A snapshot that is already running must land before the files are
        # deleted, or it would write the old cookies back; drop any coalesced
        # repeat so nothing is queued behind the clear either.
        if not self._wait_for_profile_sync():
            print("A browser profile snapshot is still running; "
                  "clearing the profile anyway.")
        self._profile_sync_again = False

        tab_view = getattr(self, "browser_tab_view", None)
        active = self.active_browser_profile_name()
        was_active = (active == name
                      or (active is None and self.builtin_profile_name() == name))
        old_pages = []
        if was_active and tab_view is not None:
            old_pages = [tab_view.get_nth_page(i)
                         for i in range(tab_view.get_n_pages())]
            self._switching_builtin_profile = True
            self._recreating_browser_tabs = True
            try:
                for page in old_pages:
                    try:
                        tab_view.close_page(page)
                    except Exception:
                        pass
            finally:
                self._recreating_browser_tabs = False
                self._switching_builtin_profile = False
            remaining = [p for p in old_pages if self._tab_index(p) >= 0]
            if remaining:
                self._show_error_dialog(
                    "Could Not Clear Browser Profile",
                    "Some browser tabs could not be closed. Close them and "
                    "try again.")
                return False
            self.sync_browser_active_view()

        try:
            profiles.clear_profile_data(name, profiles.BUILTIN_TOKEN)
        except Exception as exc:
            self._show_error_dialog(
                "Could Not Clear Browser Profile",
                f"The cookies and site data of '{name}' could not be removed:\n"
                f"{exc}")
            if was_active:
                self._applied_builtin_profile = None
                self.create_browser_tab(
                    "https://duckduckgo.com", profile_name=name)
                if self.active_browser_profile_name() == name:
                    self._applied_builtin_profile = name
                self.refresh_browser_profile_button()
            return False

        if was_active:
            self._applied_builtin_profile = None
            self.create_browser_tab(
                "https://duckduckgo.com", profile_name=name)
            if self.active_browser_profile_name() == name:
                self._applied_builtin_profile = name
            self.refresh_browser_profile_button()
        self.log_browser_message(
            f"Cleared cookies and site data for browser profile '{name}'")
        return True

    def on_profile_library_change(self, token, old_name=None, new_name=None):
        """Keep the active profile selection valid after library edits.

        Called by the profile manager when a profile was renamed (``new_name``
        set) or deleted (``new_name`` None) so the settings and any open tabs
        follow along instead of pointing at a profile that no longer exists.
        """
        from isoxya.browser import profiles
        key = "builtin_profile" if token == profiles.BUILTIN_TOKEN else "profile"
        cfg = getattr(self, "webdriver_config", None)
        if not isinstance(cfg, dict) or not old_name:
            return
        current = cfg.get(key)
        if current != old_name:
            return
        changed = False
        if new_name:
            cfg[key] = new_name
            changed = True
        else:
            names = [r["name"] for r in
                     profiles.list_library_profiles(token, adopt=False)
                     if not profiles.is_incognito(r["name"])]
            fallback = None
            if profiles.DEFAULT_PROFILE in names:
                fallback = profiles.DEFAULT_PROFILE
            elif names:
                fallback = names[0]
            if fallback:
                cfg[key] = fallback
                changed = True
            else:
                cfg.pop(key, None)
                changed = True
        if not changed:
            return
        if token == profiles.BUILTIN_TOKEN and not self.is_running:
            self._sync_applied_builtin_profile()
        try:
            self.save_app_state()
        except Exception as exc:
            print(f"Could not persist the profile change: {exc}")
