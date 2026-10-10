# -*- coding: utf-8 -*-
"""Options shown before exporting a project as a portable archive."""

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from webstudio.ui.key_handling import close_on_escape
from webstudio.browser.profiles.names import browser_token, is_incognito
from webstudio.project import load_project_actions
from webstudio.project.bundle import export_bundle
from webstudio.project.subflow_usage import used_subflows
from webstudio.projects import library as project_library
from webstudio.ui import file_dialogs
from webstudio.ui.dialog_helpers import _run_bg
from webstudio.ui.shell.errors import report_status_error


class ProjectExportDialog(Adw.Window):
    """Ask what to put beside the project in its export archive."""

    def __init__(self, parent, filepath, project_name, on_exported=None):
        super().__init__(transient_for=parent, modal=True)
        close_on_escape(self)
        # ``parent`` is the Projects window; the address book for the app
        # state (the active project, subflows, settings) lives on its parent.
        self.parent_window = getattr(parent, "parent_window", parent)
        self.filepath = filepath
        self.project_name = project_name
        self.project_config = self._load_project_config()
        self.project_actions = self._load_project_actions()
        self.on_exported = on_exported
        self.subflow_checks = []
        self.profile_switch = None
        self.chat_switch = None
        self.export_button = None
        self._exporting = False

        self.set_default_size(560, 560)
        self.set_title(f"Export '{project_name}'")
        toolbar = Adw.ToolbarView()
        self.set_content(toolbar)
        header = Adw.HeaderBar()
        toolbar.add_top_bar(header)
        self.export_button = Gtk.Button(label="Export…")
        self.export_button.add_css_class("suggested-action")
        self.export_button.connect("clicked", self._on_export)
        header.pack_end(self.export_button)

        page = Adw.PreferencesPage()
        scroller = Gtk.ScrolledWindow()
        scroller.set_child(page)
        scroller.set_vexpand(True)
        toolbar.set_content(scroller)

        self.progress_bar = Gtk.ActionBar()
        self.progress_spinner = Gtk.Spinner()
        self.progress_spinner.set_size_request(24, 24)
        self.progress_label = Gtk.Label(label="Exporting project…")
        progress_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        progress_box.set_halign(Gtk.Align.CENTER)
        progress_box.append(self.progress_spinner)
        progress_box.append(self.progress_label)
        self.progress_bar.set_center_widget(progress_box)
        self.progress_bar.set_visible(False)
        toolbar.add_bottom_bar(self.progress_bar)
        self.connect("close-request", self._on_close_request)

        group = Adw.PreferencesGroup()
        group.set_title("Archive Contents")
        group.set_description(
            "The project and its file or folder assets are always included. "
            "Choose the extras to add.")
        page.add(group)

        project_row = Adw.ActionRow(
            title="Project",
            subtitle=f"{os.path.basename(filepath)} · always included")
        project_row.add_prefix(Gtk.Image.new_from_icon_name(
            "document-save-symbolic"))
        included = Gtk.Image.new_from_icon_name("object-select-symbolic")
        included.add_css_class("dim-label")
        project_row.add_suffix(included)
        project_row.set_activatable(False)
        group.add(project_row)

        self.chat_switch = Adw.SwitchRow(
            title="AI chat",
            subtitle="Include the project's saved AI conversation")
        self.chat_switch.add_prefix(Gtk.Image.new_from_icon_name(
            "chat-message-new-symbolic"))
        self.chat_switch.set_active(True)
        group.add(self.chat_switch)

        profile_name = self._profile_name()
        ephemeral_profile = bool(profile_name and is_incognito(profile_name))
        if ephemeral_profile:
            profile_subtitle = (
                "Incognito is temporary and cannot be included in an export")
        elif profile_name:
            profile_subtitle = (f"Include '{profile_name}' with its cookies "
                                "and site data")
        else:
            profile_subtitle = (
                "No browser profile is selected for this project")
        self.profile_switch = Adw.SwitchRow(
            title="Browser profile", subtitle=profile_subtitle)
        self.profile_switch.add_prefix(Gtk.Image.new_from_icon_name(
            "web-browser-symbolic"))
        # Off by default: a profile contains cookies and site sessions.
        self.profile_switch.set_active(False)
        self.profile_switch.set_sensitive(
            bool(profile_name) and not ephemeral_profile)
        if profile_name and not ephemeral_profile:
            self.profile_switch.set_tooltip_text(
                "Profiles contain cookies and site data. Off by default.")
        group.add(self.profile_switch)

        subflows = list(getattr(self.parent_window, "subflows", None) or [])
        subflow_group = Adw.PreferencesGroup()
        subflow_group.set_title("Subflows")
        subflow_group.set_description(
            "Subflows used by this project are selected automatically. "
            "Add any others you want to include.")
        page.add(subflow_group)
        usable = [item for item in subflows if item.get("path")]
        if not usable:
            empty = Adw.ActionRow(
                title="No subflows in the library",
                subtitle="Import a project into the subflow library first.")
            empty.add_prefix(Gtk.Image.new_from_icon_name(
                "view-list-symbolic"))
            empty.set_activatable(False)
            subflow_group.add(empty)
        used_paths = {
            str(item.get("path") or "").lower()
            for item in used_subflows(self.project_actions, usable)
        }
        for item in usable:
            subflow_path = str(item["path"])
            is_used = subflow_path.lower() in used_paths
            row = Adw.SwitchRow(
                title=str(item.get("name") or "Subflow"),
                subtitle=("Used by this project" if is_used
                          else "Not used by this project"))
            row.add_prefix(Gtk.Image.new_from_icon_name(
                "view-list-symbolic"))
            row.set_tooltip_text(subflow_path)
            row.set_active(is_used)
            subflow_group.add(row)
            self.subflow_checks.append((row, subflow_path))

    def _load_project_config(self):
        """The exported project's settings, not always the open project's."""
        active = getattr(self.parent_window, "state_file_path", None)
        if active and os.path.abspath(active) == os.path.abspath(self.filepath):
            return dict(getattr(self.parent_window, "webdriver_config", None)
                        or {})
        from webstudio.project import load_project_config
        from webstudio.settings.defaults import DEFAULT_PROJECT_CONFIG
        return load_project_config(self.filepath, DEFAULT_PROJECT_CONFIG)

    def _load_project_actions(self):
        """The exported project's actions, including unsaved active edits."""
        active = getattr(self.parent_window, "state_file_path", None)
        if active and os.path.abspath(active) == os.path.abspath(self.filepath):
            return list(getattr(self.parent_window, "actions", None) or [])
        return load_project_actions(self.filepath)

    def _profile_name(self):
        config = self.project_config or {}
        name = str(config.get("builtin_profile") or "").strip()
        if not name:
            name = str(config.get("profile") or "").strip()
        return name or None

    def _profile_pair(self):
        config = self.project_config or {}
        name = self._profile_name()
        if not name:
            return None
        token = browser_token(config.get("browser"),
                              config.get("browser_type"))
        return name, token

    def _on_export(self, _button):
        # Export the in-memory version only when this is the open project.
        active = getattr(self.parent_window, "state_file_path", None)
        if active and os.path.abspath(active) == os.path.abspath(self.filepath):
            if not self.parent_window.save_app_state():
                return

        def on_file(path):
            if not path:
                return
            if not path.lower().endswith(project_library.PROJECT_EXTENSION):
                path += project_library.PROJECT_EXTENSION
            if os.path.abspath(path) == os.path.abspath(self.filepath):
                self._show_error(
                    "Choose a different file",
                    "Exporting a project onto itself would overwrite it "
                    "without making a portable copy.")
                return

            if os.path.exists(path):
                confirm = Adw.MessageDialog(
                    transient_for=self,
                    heading="Replace Existing File?",
                    body=f"'{os.path.basename(path)}' already exists. "
                         "Replacing it will permanently overwrite that file.")
                confirm.add_response("cancel", "Cancel")
                confirm.add_response("replace", "Replace")
                confirm.set_response_appearance(
                    "replace", Adw.ResponseAppearance.DESTRUCTIVE)
                confirm.set_close_response("cancel")
                confirm.connect(
                    "response",
                    lambda _dialog, response: (self._export_to(path)
                                               if response == "replace"
                                               else None))
                confirm.present()
            else:
                self._export_to(path)

        file_dialogs.save_file(
            self,
            f"Export '{self.project_name}'",
            filters=file_dialogs.project_filter(
                "WebStudio Project Archives (*.webstudio)"),
            initial_name=f"{self.project_name}.webstudio",
            on_picked=on_file,
        )

    def _export_to(self, path):
        """Start writing the export to ``path`` without blocking the UI."""
        selected = [subflow_path
                    for row, subflow_path in self.subflow_checks
                    if row.get_active()]
        profile = (self._profile_pair()
                   if self.profile_switch.get_active() else None)
        include_chat = self.chat_switch.get_active()
        self._start_export_progress()
        _run_bg(
            lambda: export_bundle(
                self.filepath, path, selected, profile,
                include_chat=include_chat),
            lambda _result: self._export_finished(path),
            self._export_failed)

    def _start_export_progress(self):
        self._exporting = True
        self.progress_bar.set_visible(True)
        self.progress_spinner.start()
        self.export_button.set_sensitive(False)

    def _stop_export_progress(self):
        self._exporting = False
        self.progress_spinner.stop()
        self.progress_bar.set_visible(False)
        self.export_button.set_sensitive(True)

    def _export_finished(self, path):
        self._stop_export_progress()
        if callable(self.on_exported):
            self.on_exported(path)
        self.close()

    def _export_failed(self, exc):
        self._stop_export_progress()
        self._show_error("Export Failed", str(exc))

    def _on_close_request(self, _window):
        # The archive is being written; closing now would orphan the worker.
        return bool(getattr(self, "_exporting", False))

    def _show_error(self, heading, body):
        report_status_error(self, body, heading=heading)
        dialog = Adw.MessageDialog(
            transient_for=self, heading=heading, body=body)
        dialog.add_response("close", "Close")
        dialog.set_close_response("close")
        dialog.present()
