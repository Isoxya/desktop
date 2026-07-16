# -*- coding: utf-8 -*-
"""Browser and WebDriver settings form."""

import copy
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, Gdk, Gio, GLib

from webstudio.browser.config import BROWSER_TYPE as BUILTIN_BROWSER_TYPE
from webstudio.browser.ui.import_from_browser import ImportFromBrowserDialog
from webstudio.command_engine.builders import settings_command
from webstudio.project import (
    backup_state_file,
    is_safe_project_name,
    save_app_state as write_state_file,
    strip_project_extension,
)
from webstudio.settings.defaults import DEFAULT_SELECTORS
from webstudio.settings.encoding import canonical_selector
from webstudio.ui.a11y import describe_icon_controls
from webstudio.ui.dialog_helpers import (
    _call_on_saved, _is_safe_project_name, _run_bg,
    _strip_project_extension, _toast,
)
from webstudio.utils.files import atomic_copy_file
from webstudio import variables as variable_module


class BrowserProfileLayoutMixin:
    def __init__(self, parent, config_dict, on_saved, on_reset=None, title=None,
                 mode="app", project_name=None, project_locked=False,
                 on_rename=None, on_lock_toggle=None, ui_config=None,
                 on_ui_saved=None):
        super().__init__(transient_for=parent, modal=True)
        self.parent_window = parent
        self.config_dict = config_dict
        self.on_saved = on_saved
        self.on_reset = on_reset
        self.mode = mode
        self.project_name = project_name
        self._project_locked = bool(project_locked)
        self.on_rename = on_rename
        self.on_lock_toggle = on_lock_toggle
        self.ui_config = ui_config if isinstance(ui_config, dict) else None
        self.on_ui_saved = on_ui_saved
        self.thumbnail_switch = None
        # Building the page selects widgets, which emits "changed" signals.
        # Keep those from looking like user edits; construction turns this
        # off once every control and its model exists.
        self._loading = True

        self.set_default_size(560, 640)
        self.set_title(title or (
            "Project Settings" if mode == self.MODE_PROJECT
            else "Preferences"))

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        # A PreferencesPage is the canonical GNOME container for grouped
        # settings: it supplies the standard page margins and spacing, so the
        # groups are not pinned to the window edges.
        page = Adw.PreferencesPage()
        self.page = page
        toolbar_view.set_content(page)

        # ---- Project identity + lock (project mode only) -------------------- #
        # Both live in one group at the top, so the two things that are about
        # *this project* as a whole read as a single, coherent block.
        self.name_entry = None
        self.lock_switch = None
        if self.mode == self.MODE_PROJECT:
            project_group = Adw.PreferencesGroup()
            project_group.set_title("This Project")
            project_group.set_description(
                "Applies only to the project that is currently open.")

            name_row = Adw.EntryRow()
            name_row.set_title("Name")
            name_row.set_text(project_name or "")
            name_row.set_show_apply_button(True)
            name_row.connect("apply", self.on_name_applied)
            # Also rename while typing (debounced), so a name is never lost by
            # closing the dialog without pressing Enter/Apply.
            name_row.connect("changed", self._on_name_changed)
            self.name_entry = name_row
            self.name_row = name_row
            project_group.add(name_row)

            lock_row = Adw.SwitchRow()
            lock_row.set_title("Lock Editing")
            lock_row.set_subtitle(
                "Actions and variables become read-only, so a working automation "
                "cannot be damaged by a stray click, drag or delete.")
            lock_row.set_active(self._project_locked)
            lock_row.connect("notify::active", self.on_lock_switch_toggled)
            self.lock_switch = lock_row
            project_group.add(lock_row)

            page.add(project_group)

        # Browser, profile and selector choices belong to the open project.
        # Preferences only edits application-wide execution and UI behavior,
        # so it neither displays nor persists these controls.
        browser_group = Adw.PreferencesGroup()
        browser_group.set_title("Browser")
        if self.mode == self.MODE_PROJECT:
            page.add(browser_group)
        self.browser_group = browser_group

        # The built-in browser ships with WebStudio and needs no driver, so it
        # is always the first choice in the dropdown.
        self.available_browsers = self.scan_installed_browsers()
        browser_labels = [b["label"] for b in self.available_browsers]

        if not browser_labels:
            browser_labels = ["Chrome"]
            self.available_browsers = [{"label": "Chrome", "name": "Chrome", "type": "system", "app_id": "com.google.Chrome", "exec": "google-chrome"}]

        self.browser_model = Gtk.StringList.new(browser_labels)
        self.browser_dropdown = Adw.ComboRow()
        self.browser_dropdown.set_title("Browser")
        self.browser_dropdown.set_model(self.browser_model)
        self.browser_dropdown.connect("notify::selected", self.on_browser_row_changed)

        curr_browser_name = self.config_dict.get("browser", "Chrome")
        curr_browser_type = self.config_dict.get("browser_type", "system")
        curr_app_id = self.config_dict.get("browser_app_id", "com.google.Chrome")

        selected_idx = 0
        for i, b in enumerate(self.available_browsers):
            if b["name"] == curr_browser_name and b["type"] == curr_browser_type and b["app_id"] == curr_app_id:
                selected_idx = i
                break
        else:
            # Older configs may miss browser_app_id; still restore name+type.
            for i, b in enumerate(self.available_browsers):
                if b["name"] == curr_browser_name and b["type"] == curr_browser_type:
                    selected_idx = i
                    break
        self.browser_dropdown.set_selected(selected_idx)
        self.browser_group.add(self.browser_dropdown)

        self.profile_model = Gtk.StringList.new(["Default"])
        self.profile_dropdown = Adw.ComboRow()
        self.profile_dropdown.set_title("Profile")
        self.profile_dropdown.set_model(self.profile_model)
        self.profile_dropdown.connect("notify::selected", self._on_profile_row_changed)
        self.browser_group.add(self.profile_dropdown)

        selector_row = Adw.ComboRow()
        selector_row.set_title("Default Selector")
        selector_row.set_subtitle("How elements are located by default")
        self.selectors_list = list(DEFAULT_SELECTORS)
        self.selector_model = Gtk.StringList.new(self.selectors_list)
        self.selector_dropdown = selector_row
        selector_row.set_model(self.selector_model)
        curr_selector = self.config_dict.get("default_selector", "XPath")
        try:
            selector_row.set_selected(self.selectors_list.index(curr_selector))
        except ValueError:
            selector_row.set_selected(0)
        selector_row.connect("notify::selected", self._on_setting_changed)
        self.browser_group.add(selector_row)

        self.execution_group = None
        if self.mode == self.MODE_APP:
            execution_group = Adw.PreferencesGroup()
            execution_group.set_title("Execution")
            execution_group.set_description(
                "Safety and recovery options for long-running workflows. "
                "These apply to every project. 0 means unlimited.")
            self.execution_group = execution_group

            self.max_loop_row = Adw.SpinRow.new_with_range(0, 1000000, 1000)
            self.max_loop_row.set_digits(0)
            self.max_loop_row.set_title("Maximum Loop Iterations")
            self.max_loop_row.set_subtitle(
                "Stops Repeat, While, and For Each loops that run too long")
            try:
                self.max_loop_row.set_value(int(
                    self.config_dict.get("max_loop_iterations", 10000)))
            except (TypeError, ValueError):
                self.max_loop_row.set_value(10000)
            self.max_loop_row.connect(
                "notify::value", self._on_setting_changed)
            execution_group.add(self.max_loop_row)

            self.run_timeout_row = Adw.SpinRow.new_with_range(0, 86400, 60)
            self.run_timeout_row.set_digits(0)
            self.run_timeout_row.set_title("Run Timeout (seconds)")
            self.run_timeout_row.set_subtitle(
                "Stops a run that exceeds this many seconds; 0 means no "
                "deadline")
            try:
                self.run_timeout_row.set_value(int(
                    self.config_dict.get("run_timeout", 0)))
            except (TypeError, ValueError):
                self.run_timeout_row.set_value(0)
            self.run_timeout_row.connect(
                "notify::value", self._on_setting_changed)
            execution_group.add(self.run_timeout_row)

            journal_row = Adw.SwitchRow()
            journal_row.set_title("Save Run Journal")
            journal_row.set_subtitle(
                "Allow resuming after a crash. Off by default; journals are "
                "written after every completed action and can contain "
                "variable values, including secrets.")
            self.run_journal_row = journal_row
            journal_row.set_active(bool(
                self.config_dict.get("run_journal", False)))
            journal_row.connect("notify::active", self._on_setting_changed)
            execution_group.add(journal_row)

            self.failure_snapshots_row = Adw.SwitchRow()
            self.failure_snapshots_row.set_title("Capture Failure Snapshot")
            self.failure_snapshots_row.set_subtitle(
                "Save a screenshot and page HTML with the run report when an "
                "action fails. Off by default; snapshots can contain "
                "secrets.")
            self.failure_snapshots_row.set_active(bool(
                self.config_dict.get("failure_snapshots", False)))
            self.failure_snapshots_row.connect(
                "notify::active", self._on_setting_changed)
            execution_group.add(self.failure_snapshots_row)
            page.add(execution_group)

        if self.mode == self.MODE_APP and self.ui_config is not None:
            variables_group = Adw.PreferencesGroup()
            variables_group.set_title("Variables")
            variables_group.set_description(
                "Applies to every project; the open project is not changed.")
            self.variables_group = variables_group

            thumbnail_row = Adw.SwitchRow()
            thumbnail_row.set_title("Show File and Folder Thumbnails")
            thumbnail_row.set_subtitle(
                "Show preview images and file-type icons beside file and "
                "folder variables in the variables sidebar.")
            thumbnail_row.set_active(bool(
                self.ui_config.get("show_variable_thumbnails", True)))
            thumbnail_row.connect(
                "notify::active", self._on_thumbnail_toggled)
            self.thumbnail_switch = thumbnail_row
            variables_group.add(thumbnail_row)
            page.add(variables_group)

            debug_group = Adw.PreferencesGroup()
            debug_group.set_title("Debugging")
            debug_group.set_description(
                "Applies to every project; the open project is not changed.")
            self.debug_group = debug_group

            debug_row = Adw.SwitchRow()
            debug_row.set_title("Debug Options")
            debug_row.set_subtitle(
                "Show breakpoint toggles, the paused-run step toolbar, and "
                "run reports. Turning this off hides them and stops writing "
                "run reports.")
            debug_row.set_active(bool(
                self.ui_config.get("debug_options", True)))
            debug_row.connect(
                "notify::active", self._on_debug_options_toggled)
            self.debug_options_row = debug_row
            debug_group.add(debug_row)
            page.add(debug_group)

        # ---- Flatpak helper (only relevant to a flatpak Firefox) ----------- #
        self.override_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.override_box.add_css_class("code-editor-frame")
        self.override_box.set_margin_top(8)
        self.override_box.set_margin_bottom(8)
        self.override_box.set_margin_start(12)
        self.override_box.set_margin_end(12)

        override_desc = Gtk.Label(
            label="To let GeckoDriver reach a flatpak Firefox profile, grant "
                  "host filesystem access with these overrides:"
        )
        override_desc.set_halign(Gtk.Align.START)
        override_desc.set_wrap(True)
        self.override_box.append(override_desc)

        cmd1_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.cmd1_entry = Gtk.Entry()
        self.cmd1_entry.set_text("flatpak override --user --filesystem=host org.mozilla.firefox")
        self.cmd1_entry.set_hexpand(True)
        self.cmd1_entry.set_editable(False)
        cmd1_box.append(self.cmd1_entry)

        copy1_btn = Gtk.Button(icon_name="edit-copy-symbolic")
        copy1_btn.set_tooltip_text("Copy Override Command")
        copy1_btn.connect("clicked", lambda b: self.copy_to_clipboard(self.cmd1_entry.get_text()))
        cmd1_box.append(copy1_btn)

        run1_btn = Gtk.Button(label="Apply")
        run1_btn.add_css_class("suggested-action")
        run1_btn.set_tooltip_text("Apply override immediately via background process")
        run1_btn.connect("clicked", lambda b: self.run_shell_cmd(self.cmd1_entry.get_text(), "Firefox Flatpak override applied successfully!"))
        cmd1_box.append(run1_btn)
        self.override_box.append(cmd1_box)

        cmd2_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.cmd2_entry = Gtk.Entry()
        self.cmd2_entry.set_text("flatpak override --user --reset org.mozilla.firefox")
        self.cmd2_entry.set_hexpand(True)
        self.cmd2_entry.set_editable(False)
        cmd2_box.append(self.cmd2_entry)

        copy2_btn = Gtk.Button(icon_name="edit-copy-symbolic")
        copy2_btn.set_tooltip_text("Copy Reset Command")
        copy2_btn.connect("clicked", lambda b: self.copy_to_clipboard(self.cmd2_entry.get_text()))
        cmd2_box.append(copy2_btn)

        run2_btn = Gtk.Button(label="Reset")
        run2_btn.add_css_class("destructive-action")
        run2_btn.set_tooltip_text("Reset overrides immediately via background process")
        run2_btn.connect("clicked", lambda b: self.run_shell_cmd(self.cmd2_entry.get_text(), "Firefox Flatpak override reset successfully!"))
        cmd2_box.append(run2_btn)
        self.override_box.append(cmd2_box)

        flatpak_group = Adw.PreferencesGroup()
        flatpak_group.set_title("Firefox Flatpak Helper")
        flatpak_group.add(self.override_box)
        self.flatpak_group = flatpak_group
        if self.mode == self.MODE_PROJECT:
            page.add(flatpak_group)

        if self.mode == self.MODE_APP:
            # Only the application-wide defaults can be reset; a single project
            # has no "reset" that would not also wipe the user's work.
            reset_group = Adw.PreferencesGroup()
            reset_group.set_title("Reset")
            reset_row = Adw.ActionRow()
            reset_row.set_title("Reset Application to Defaults")
            reset_row.set_subtitle(
                "Keeps a timestamped backup of the current project first.")
            reset_btn = Gtk.Button(label="Reset")
            reset_btn.add_css_class("destructive-action")
            reset_btn.set_valign(Gtk.Align.CENTER)
            reset_btn.connect("clicked", self.on_reset_clicked)
            reset_row.add_suffix(reset_btn)
            reset_group.add(reset_row)
            page.add(reset_group)

        self.populate_profile_list()
        self._sync_flatpak_helper()
        self._loading = False

    def build_page(self):
        """The settings page, reusable by the Settings window."""
        return self.page

    def _on_setting_changed(self, *_args):
        if getattr(self, "_loading", False):
            return
        self._apply_config()

    def _on_thumbnail_toggled(self, row, _pspec):
        """Save the variables-list preview preference immediately."""
        if getattr(self, "_loading", False) or self.ui_config is None:
            return
        self.ui_config["show_variable_thumbnails"] = bool(row.get_active())
        if callable(self.on_ui_saved):
            self.on_ui_saved(copy.deepcopy(self.ui_config), None)

    def _on_debug_options_toggled(self, row, _pspec):
        """Save the application-wide debug visibility preference."""
        if getattr(self, "_loading", False) or self.ui_config is None:
            return
        self.ui_config["debug_options"] = bool(row.get_active())
        if callable(self.on_ui_saved):
            self.on_ui_saved(copy.deepcopy(self.ui_config), None)
