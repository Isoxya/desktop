# -*- coding: utf-8 -*-
"""Options shown before exporting a project as a portable archive."""

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib, Gtk

from webstudio.browser.profiles.names import browser_token
from webstudio.project.bundle import export_bundle
from webstudio.projects import library as project_library
from webstudio.ui.dialog_helpers import _run_bg


class ProjectExportDialog(Adw.Window):
    """Ask what to put beside the project in its export archive."""

    def __init__(self, parent, filepath, project_name, on_exported=None):
        super().__init__(transient_for=parent, modal=True)
        # ``parent`` is the Projects window; the address book for the app
        # state (the active project, subflows, settings) lives on its parent.
        self.parent_window = getattr(parent, "parent_window", parent)
        self.filepath = filepath
        self.project_name = project_name
        self.project_config = self._load_project_config()
        self.on_exported = on_exported
        self.subflow_checks = []
        self.profile_switch = None
        self.chat_switch = None
        self.export_button = None
        self._exporting = False

        self.set_default_size(520, 450)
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
        group.set_title("Include in the Archive")
        group.set_description(
            "The project itself and its file or folder assets are always "
            "included. Their paths are rewritten when the archive is "
            "imported, so they keep working. The AI chat can be left out.")
        page.add(group)

        project_row = Adw.ActionRow(
            title="Project", subtitle=os.path.basename(filepath))
        project_row.add_prefix(Gtk.Image.new_from_icon_name(
            "document-save-symbolic"))
        checked = Gtk.CheckButton()
        checked.set_active(True)
        checked.set_sensitive(False)
        project_row.add_suffix(checked)
        group.add(project_row)

        self.chat_switch = Adw.SwitchRow(
            title="AI chat",
            subtitle="Include the project's saved AI conversation")
        self.chat_switch.set_active(True)
        group.add(self.chat_switch)

        subflows = list(getattr(self.parent_window, "subflows", None) or [])
        subflow_group = Adw.PreferencesGroup()
        subflow_group.set_title("Subflow Projects")
        subflow_group.set_description(
            "Only the projects this archive needs. They are installed into "
            "the receiving app's subflow library on import.")
        page.add(subflow_group)
        usable = [item for item in subflows if item.get("path")]
        if not usable:
            empty = Adw.ActionRow(
                title="No imported subflows",
                subtitle="The subflow library is empty.")
            empty.set_activatable(False)
            subflow_group.add(empty)
        for item in usable:
            row = Adw.SwitchRow(
                title=str(item.get("name") or "Subflow"),
                subtitle=str(item.get("path") or ""))
            row.set_active(True)
            subflow_group.add(row)
            self.subflow_checks.append((row, item["path"]))

        profile_name = self._profile_name()
        self.profile_switch = Adw.SwitchRow(
            title="Browser profile",
            subtitle=(f"Include the profile '{profile_name}' and its cookies "
                      "and site data" if profile_name
                      else "This project's browser configuration has no "
                           "profile"))
        # Off by default: a profile contains cookies and site sessions.
        self.profile_switch.set_active(False)
        self.profile_switch.set_sensitive(bool(profile_name))
        group.add(self.profile_switch)

        note = Adw.ActionRow(
            title="Browser profile is private",
            subtitle="It is not included unless you switch it on above.")
        note.set_activatable(False)
        note.add_css_class("dim-label")
        group.add(note)

    def _load_project_config(self):
        """The exported project's settings, not always the open project's."""
        active = getattr(self.parent_window, "state_file_path", None)
        if active and os.path.abspath(active) == os.path.abspath(self.filepath):
            return dict(getattr(self.parent_window, "webdriver_config", None)
                        or {})
        from webstudio.project import load_project_config
        from webstudio.settings.defaults import DEFAULT_WEBDRIVER_CONFIG
        return load_project_config(self.filepath, DEFAULT_WEBDRIVER_CONFIG)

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
        dialog = Gtk.FileDialog.new()
        dialog.set_title(f"Export '{self.project_name}'")
        dialog.set_initial_name(f"{self.project_name}.webstudio")
        file_filter = Gtk.FileFilter()
        file_filter.set_name("WebStudio Project Archives (*.webstudio)")
        file_filter.add_pattern("*.webstudio")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(file_filter)
        dialog.set_filters(filters)
        dialog.set_default_filter(file_filter)

        def on_file(dlg, result):
            try:
                file = dlg.save_finish(result)
            except GLib.Error:
                return
            path = file.get_path() if file is not None else None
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

        dialog.save(self, None, on_file)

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
        dialog = Adw.MessageDialog(
            transient_for=self, heading=heading, body=body)
        dialog.add_response("close", "Close")
        dialog.set_close_response("close")
        dialog.present()
