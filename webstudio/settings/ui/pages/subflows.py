# -*- coding: utf-8 -*-
"""Settings page for the application-level subflow project library."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib, Gtk

from webstudio.command_engine.builders import (
    subflow_add_command, subflow_export_command, subflow_import_command,
)
from webstudio.command_engine.language import SEPARATOR, escape_piece
from webstudio.project.subflows import input_names


class SubflowsPage:
    """List imported subflow projects and manage their files."""

    def __init__(self, parent_window, settings_window=None):
        self.parent_window = parent_window
        self.settings_window = settings_window
        self.page = None
        self.list_group = None
        self._subflow_rows = []

    def build_page(self):
        self.page = Adw.PreferencesPage()
        self.list_group = Adw.PreferencesGroup()
        self.list_group.set_title("Subflow Library")
        self.list_group.set_description(
            "Any normal WebStudio project file can be imported here. Its "
            "variables are the inputs of the Call_Subflow block.")
        self.page.add(self.list_group)
        self.refresh()
        return self.page

    def build_bottom_bar(self):
        """The New/Import action bar, matching the other manager pages."""
        existing = getattr(self, "_bottom_bar", None)
        if existing is not None:
            return existing

        add_button = Gtk.Button(label="New Subflow")
        add_button.add_css_class("suggested-action")
        add_button.add_css_class("pill")
        add_button.add_css_class("large-pill-btn")
        add_button.set_tooltip_text(
            "Create a new project file in the subflow library")
        add_button.connect("clicked", self._on_add)

        import_button = Gtk.Button(label="Import Project…")
        import_button.add_css_class("pill")
        import_button.add_css_class("large-pill-btn")
        import_button.set_tooltip_text(
            "Copy an existing project file into the subflow library")
        import_button.connect("clicked", self._on_import)

        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        inner.set_halign(Gtk.Align.CENTER)
        inner.append(add_button)
        inner.append(import_button)

        # `set_center_widget` ignores the widget's own margins, so the padding
        # goes on a wrapper the bar actually lays out.
        wrap = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        wrap.set_halign(Gtk.Align.CENTER)
        wrap.set_margin_top(10)
        wrap.set_margin_bottom(10)
        wrap.set_margin_start(12)
        wrap.set_margin_end(12)
        wrap.append(inner)

        bar = Gtk.ActionBar()
        bar.set_center_widget(wrap)
        self.import_button = import_button
        self.add_button = add_button
        self._bottom_bar = bar
        self._sync_sensitive(add_button, import_button)
        return bar

    def _sync_sensitive(self, add_button=None, import_button=None):
        locked = (self.parent_window.is_running
                  or self.parent_window.edits_locked())
        for button in (add_button, import_button):
            if button is not None:
                button.set_sensitive(not locked)

    def refresh(self):
        if self.list_group is None:
            return
        self._sync_sensitive(
            getattr(self, "add_button", None),
            getattr(self, "import_button", None))
        self._clear_group(self.list_group, self._subflow_rows)
        subflows = getattr(self.parent_window, "subflows", None) or []
        if not subflows:
            empty = Adw.ActionRow(
                title="No subflows imported",
                subtitle="Import a project file to reuse it from any flow.")
            empty.set_activatable(False)
            self.list_group.add(empty)
            self._subflow_rows.append(empty)
            return
        for subflow in subflows:
            row = self._subflow_row(subflow)
            self.list_group.add(row)
            self._subflow_rows.append(row)

    @staticmethod
    def _clear_group(group, rows):
        """Remove only the rows this page added.

        An ``Adw.PreferencesGroup`` also contains an internal list box, so
        walking ``get_first_child()`` would find that box, fail to remove it,
        and spin forever.  Keeping our own row list avoids that trap.
        """
        remove = getattr(group, "remove", None)
        for row in list(rows):
            if callable(remove):
                try:
                    remove(row)
                except Exception:
                    pass
        rows.clear()

    def _subflow_row(self, subflow):
        name = str(subflow.get("name") or "Subflow")
        names = input_names(subflow)
        path = str(subflow.get("path") or "")
        details = []
        if names:
            details.append("Inputs: " + ", ".join(names))
        else:
            details.append("No inputs")
        if path:
            details.append(path)
        row = Adw.ActionRow(title=name, subtitle=" · ".join(details))
        row.set_subtitle_lines(2)
        row.set_activatable(False)

        locked = (self.parent_window.is_running
                  or self.parent_window.edits_locked())
        open_button = self._icon_button(
            "document-open-symbolic", "Open as a project",
            lambda _b: self._on_open(subflow))
        export = self._icon_button(
            "document-save-symbolic", "Export project",
            lambda _b: self._on_export(subflow))
        delete = self._icon_button(
            "user-trash-symbolic", "Remove from the subflow library",
            lambda _b: self._on_delete(subflow))
        delete.add_css_class("error")
        for button in (open_button, export, delete):
            button.set_sensitive(not locked)
            row.add_suffix(button)
        return row

    @staticmethod
    def _icon_button(icon, tooltip, callback):
        button = Gtk.Button(icon_name=icon)
        button.add_css_class("flat")
        button.set_valign(Gtk.Align.CENTER)
        button.set_tooltip_text(tooltip)
        button.set_accessible_role(Gtk.AccessibleRole.BUTTON)
        button.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
        button.connect("clicked", callback)
        return button

    def _dialog_parent(self):
        """Keep dialogs above the Settings window when this page is embedded."""
        return self.settings_window or self.parent_window

    def _run(self, line, context=None):
        changed = self.parent_window.run_edit_command(line, context=context)
        if changed:
            self.refresh()
        return changed

    def _on_add(self, _button):
        if self.parent_window.is_running or self.parent_window.edits_locked():
            return
        dialog = Adw.Window(transient_for=self._dialog_parent(), modal=True)
        dialog.set_default_size(380, 190)
        dialog.set_title("New Subflow Project")
        toolbar = Adw.ToolbarView()
        dialog.set_content(toolbar)
        toolbar.add_top_bar(Adw.HeaderBar())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(20)
        box.set_margin_bottom(20)
        box.set_margin_start(20)
        box.set_margin_end(20)
        entry = Gtk.Entry()
        entry.set_placeholder_text("my_subflow")
        box.append(entry)
        create = Gtk.Button(label="Create")
        create.add_css_class("suggested-action")
        box.append(create)
        toolbar.set_content(box)

        def on_create(_button):
            name = entry.get_text().strip()
            if not name:
                return
            self._run(subflow_add_command(name))
            dialog.close()

        create.connect("clicked", on_create)
        entry.connect("activate", on_create)
        dialog.present()

    def _on_open(self, subflow):
        path = str(subflow.get("path") or "")
        if not path:
            return

        def loaded():
            if self.settings_window is not None:
                self.settings_window.close()
            else:
                self.refresh()

        self.parent_window.request_open_project(
            path, on_loaded=loaded, transient_for=self.settings_window)

    def _on_delete(self, subflow):
        if self.parent_window.is_running or self.parent_window.edits_locked():
            return
        name = str(subflow.get("name") or "this subflow")
        dialog = Adw.MessageDialog(
            transient_for=self._dialog_parent(),
            heading="Remove Subflow?",
            body=f'Remove "{name}" from the subflow library? Calls to it '
                 "will show as missing until the project is imported again.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("delete", "Remove")
        dialog.set_response_appearance(
            "delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")

        def on_response(dlg, response_id):
            if response_id == "delete":
                reference = str(subflow.get("id") or name)
                line = SEPARATOR.join(
                    escape_piece(piece)
                    for piece in ("subflows", "delete", reference))
                self._run(line)

        dialog.connect("response", on_response)
        dialog.present()

    def _file_dialog(self, title, initial_name=None):
        dialog = Gtk.FileDialog.new()
        dialog.set_title(title)
        if initial_name:
            dialog.set_initial_name(initial_name)
        file_filter = Gtk.FileFilter()
        file_filter.set_name("WebStudio Projects (*.webstudio)")
        file_filter.add_pattern("*.webstudio")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(file_filter)
        dialog.set_filters(filters)
        dialog.set_default_filter(file_filter)
        return dialog

    def _on_import(self, _button):
        if self.parent_window.is_running or self.parent_window.edits_locked():
            return
        dialog = self._file_dialog("Import Project as Subflow")

        def on_open(dlg, result):
            try:
                file = dlg.open_finish(result)
            except GLib.Error:
                return
            path = file.get_path() if file is not None else None
            if path:
                self._import_path(path)

        dialog.open(self._dialog_parent(), None, on_open)

    def _import_path(self, path):
        from webstudio.project.bundle import bundle_extras

        subflows, profile = bundle_extras(path)
        if not subflows and profile is None:
            self._run(subflow_import_command(path))
            return

        from webstudio.browser.ui.profile_prompt import prompt_bundle_extras

        def on_choice(choice):
            if choice is None:
                return
            context = {
                "install_embedded_profile": choice["install_profile"],
                "install_embedded_subflows": choice["install_subflows"],
                "profile_name": choice["profile_name"],
                "profile_token": choice["profile_token"],
            }
            self._run(subflow_import_command(path), context=context)

        prompt_bundle_extras(
            self.settings_window or self.parent_window,
            profile, subflows, on_choice)

    def _on_export(self, subflow):
        if self.parent_window.is_running or self.parent_window.edits_locked():
            return
        name = str(subflow.get("name") or "subflow")
        dialog = self._file_dialog(
            f"Export Subflow '{name}'", initial_name=name + ".webstudio")

        def on_save(dlg, result):
            try:
                file = dlg.save_finish(result)
            except GLib.Error:
                return
            path = file.get_path() if file is not None else None
            if path:
                self._run(subflow_export_command(
                    str(subflow.get("id") or name), path))

        dialog.save(self._dialog_parent(), None, on_save)
