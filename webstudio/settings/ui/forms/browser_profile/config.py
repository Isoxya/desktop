# -*- coding: utf-8 -*-
"""Browser and WebDriver settings form."""

import copy
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, Gdk, Gio, GLib

from webstudio.browser.ui.import_from_browser import ImportFromBrowserDialog
from webstudio.command_engine.builders import settings_command
from webstudio.project import (
    backup_state_file,
    is_safe_project_name,
    save_app_state as write_state_file,
    strip_project_extension,
)
from webstudio.settings.encoding import canonical_selector
from webstudio.ui.a11y import describe_icon_controls
from webstudio.ui.dialog_helpers import (
    _call_on_saved, _is_safe_project_name, _run_bg,
    _strip_project_extension, _toast,
)
from webstudio.utils.files import atomic_copy_file
from webstudio import variables as variable_module


class BrowserProfileConfigMixin:
    def _apply_config(self):
        """Persist the current widget values; returns True on success.

        Project Settings is command-backed.  Preferences is application-wide
        and keeps its direct save path.
        """
        if self.mode == self.MODE_PROJECT:
            return self._apply_project_config()
        new_config = self._collect_config()
        ok = _call_on_saved(self.on_saved, new_config, None) is not False
        live = self._live_config()
        if live is not None and live is not self.config_dict:
            self.config_dict = live
        return ok

    def _live_config(self):
        """The window's current config for this dialog's mode, if reachable."""
        parent = self.parent_window
        if parent is None:
            return None
        if self.mode == self.MODE_PROJECT:
            return getattr(parent, "webdriver_config", None)
        return getattr(parent, "default_webdriver_config", None)

    def _run_project_settings(self, settings):
        """Apply project settings through ``settings\\set`` and re-sync.

        The re-sync is deferred to the idle loop.  A profile change can be
        started from inside a ``GtkDropDown`` popup: rebuilding that dropdown
        (and its internal ListView) synchronously while the activation signal
        is still running leaves GTK handling a destroyed list view, which
        crashes the process.  Letting the current event finish first keeps the
        widget tree intact.
        """
        runner = getattr(self.parent_window, "run_edit_command", None)
        if not callable(runner):
            return False
        line = settings_command(settings)
        ok = runner(line, context={"from_settings_dialog": True})
        self._schedule_sync_from_window()
        return bool(ok)

    def _schedule_sync_from_window(self):
        """Coalesce a re-sync until the current GTK signal has finished."""
        if getattr(self, "_sync_from_window_id", None) is not None:
            return
        self._sync_from_window_id = GLib.idle_add(
            self._sync_from_window_idle)

    def _sync_from_window_idle(self):
        self._sync_from_window_id = None
        self._sync_from_window()
        return False

    def _apply_project_config(self):
        """Turn the changed project widgets into one ``settings\\set`` line."""
        if getattr(self, "_loading", False):
            return True
        live = self._live_config()
        live = live if isinstance(live, dict) else {}
        settings = []

        browser = self._selected_browser()
        browser_changed = (browser is not None
                           and not self._same_browser(browser, live))
        if browser_changed:
            label = str(browser.get("label") or browser.get("name") or "")
            if label:
                settings.append(("browser", label))
        else:
            profile = self._selected_profile_name()
            if (profile is not None
                    and profile != self._live_profile_name(live)):
                settings.append(("profile", profile))

        selector_index = self.selector_dropdown.get_selected()
        selector = (self.selectors_list[selector_index]
                    if 0 <= selector_index < len(self.selectors_list)
                    else self.selectors_list[0])
        live_selector = (canonical_selector(
            live.get("default_selector")) or self.selectors_list[0])
        if selector != live_selector:
            settings.append(("default_selector", selector))

        # Execution limits and recovery options are application-wide
        # Preferences, not project settings, so they are absent here.
        if not settings:
            return True
        return self._run_project_settings(settings)

    def _sync_from_window(self):
        """Show the live project values after a command (or a refusal)."""
        parent = self.parent_window
        live = self._live_config()
        if isinstance(live, dict) and self.config_dict is not live:
            self.config_dict.clear()
            self.config_dict.update(copy.deepcopy(live))

        if self.mode == self.MODE_PROJECT:
            name_getter = getattr(parent, "project_name", None)
            if callable(name_getter):
                self.project_name = str(name_getter() or "")
                self._set_name_text(self.project_name)
                self.set_title(f"Project Settings — {self.project_name}")
            locked_getter = getattr(parent, "edits_locked", None)
            locked = (bool(locked_getter()) if callable(locked_getter)
                      else bool(getattr(parent, "project_locked", False)))
            self._project_locked = locked
            self.sync_lock_switch(locked)

        self._loading = True
        try:
            if isinstance(live, dict):
                index = 0
                for position, browser in enumerate(self.available_browsers):
                    if self._same_browser(browser, live):
                        index = position
                        break
                else:
                    for position, browser in enumerate(self.available_browsers):
                        if (str(browser.get("name") or "")
                                == str(live.get("browser") or "")
                                and str(browser.get("type") or "")
                                == str(live.get("browser_type") or "")):
                            index = position
                            break
                if self.browser_dropdown.get_selected() != index:
                    self.browser_dropdown.set_selected(index)
            self.populate_profile_list()
            selector = (canonical_selector(
                (live or {}).get("default_selector"))
                or self.selectors_list[0])
            try:
                self.selector_dropdown.set_selected(
                    self.selectors_list.index(selector))
            except ValueError:
                self.selector_dropdown.set_selected(0)
            if self.mode == self.MODE_APP:
                try:
                    self.max_loop_row.set_value(int(
                        (live or {}).get("max_loop_iterations", 10000)))
                except (TypeError, ValueError):
                    self.max_loop_row.set_value(10000)
                try:
                    self.run_timeout_row.set_value(int(
                        (live or {}).get("run_timeout", 0)))
                except (TypeError, ValueError):
                    self.run_timeout_row.set_value(0)
                self.run_journal_row.set_active(bool(
                    (live or {}).get("run_journal", False)))
                self.failure_snapshots_row.set_active(bool(
                    (live or {}).get("failure_snapshots", False)))
            ui_live = getattr(parent, "ui_preferences", None)
            thumbnail_switch = getattr(self, "thumbnail_switch", None)
            if thumbnail_switch is not None and isinstance(ui_live, dict):
                thumbnail_switch.set_active(bool(
                    ui_live.get("show_variable_thumbnails", True)))
            debug_switch = getattr(self, "debug_options_row", None)
            if debug_switch is not None and isinstance(ui_live, dict):
                debug_switch.set_active(bool(
                    ui_live.get("debug_options", True)))
        finally:
            self._loading = False
        self._sync_flatpak_helper()

    def _sync_flatpak_helper(self):
        """Show the Flatpak helper only for a flatpak Firefox.

        Hiding the whole group matters: hiding just the inner box leaves the
        "Firefox Flatpak Helper" heading behind with nothing under it.
        """
        b_idx = self.browser_dropdown.get_selected()
        browser_obj = (self.available_browsers[b_idx]
                       if 0 <= b_idx < len(self.available_browsers) else None)
        show = bool(browser_obj
                    and browser_obj["name"] == "Firefox"
                    and browser_obj["type"] == "flatpak")
        self.override_box.set_visible(show)
        self.flatpak_group.set_visible(show)

    def _collect_config(self):
        """Write the application-wide widget choices back and return them.

        Browser, profile and selector widgets are project-only.  They are not
        part of Preferences, so this method deliberately ignores them even
        though the shared form class still constructs them.
        """
        cfg = self.config_dict
        cfg["max_loop_iterations"] = int(self.max_loop_row.get_value())
        cfg["run_timeout"] = int(self.run_timeout_row.get_value())
        cfg["run_journal"] = bool(self.run_journal_row.get_active())
        cfg["failure_snapshots"] = bool(
            self.failure_snapshots_row.get_active())
        # Return a snapshot, never the live dict: the save handler owns the live
        # one and must not have it mutated out from under it mid-write.
        return copy.deepcopy(cfg)

    def on_reset_clicked(self, button):
        confirm_dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Reset Application?",
            body="This will replace all actions, variables, and configuration options with defaults. "
                 "A timestamped backup of the current project is kept first, and the reset can still be undone."
        )
        confirm_dialog.add_response("cancel", "Cancel")
        confirm_dialog.add_response("reset", "Reset Everything")
        confirm_dialog.set_response_appearance("reset", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_response(dialog, response_id):
            if response_id == "reset":
                self.on_reset()
                self.close()

        confirm_dialog.connect("response", on_response)
        confirm_dialog.present()
