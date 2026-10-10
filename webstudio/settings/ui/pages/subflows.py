# -*- coding: utf-8 -*-
"""Settings page for the application-level subflow project library."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from webstudio.ui.key_handling import close_on_escape
from webstudio.project.subflows import (
    SUBFLOW_TAB_MODE_LABELS, SUBFLOW_TAB_SEPARATE, create_subflow,
    delete_subflow, export_subflow, import_subflow_file, input_names,
    load_library, subflow_call_settings,
)
from webstudio.projects.importing import SubflowImporter
from webstudio.ui import file_dialogs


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
            "Any normal WebStudio project file can be imported here. Edit a "
            "subflow and open Configure to choose which variables are "
            "exposed to the Call_Subflow block.")
        self.page.add(self.list_group)
        self.refresh()
        from webstudio.ui.library_monitor import DirectoryWatcher
        from webstudio.project.subflows import SUBFLOW_LIBRARY_DIR

        self._watcher = DirectoryWatcher(
            SUBFLOW_LIBRARY_DIR, self._reload_library)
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
        # The library belongs to the application, so a locked project must
        # not make it read-only.  A run still owns the files it is using.
        running = bool(self.parent_window.is_running)
        for button in (add_button, import_button):
            if button is not None:
                button.set_sensitive(not running)

    def refresh(self):
        if self.list_group is None:
            return
        self._sync_sensitive(
            getattr(self, "add_button", None),
            getattr(self, "import_button", None))
        self._clear_group(self.list_group, self._subflow_rows)
        # This page manages the application library; a project's own
        # subflows are looked after from its graph.
        subflows = [item for item in
                    getattr(self.parent_window, "subflows", None) or []
                    if not item.get("local")]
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
        description = str(subflow.get("subflow_description") or "").strip()
        if description:
            details.append(description)
        if names:
            details.append("Inputs: " + ", ".join(names))
        else:
            details.append("No inputs")
        call = subflow_call_settings(subflow)
        tab_mode = str(call.get("tab_mode") or "")
        if tab_mode == SUBFLOW_TAB_SEPARATE:
            tab = SUBFLOW_TAB_MODE_LABELS.get(tab_mode, tab_mode)
            profile = call.get("tab_profile")
            details.append(f"{tab}: {profile}" if profile else tab)
        if path:
            details.append(path)
        row = Adw.ActionRow(title=name, subtitle=" · ".join(details))
        row.set_subtitle_lines(3)
        row.set_activatable(False)

        running = bool(self.parent_window.is_running)
        open_button = self._icon_button(
            "document-edit-symbolic", "Edit subflow",
            lambda _b: self._on_open(subflow))
        export = self._icon_button(
            "document-save-symbolic", "Export project",
            lambda _b: self._on_export(subflow))
        delete = self._icon_button(
            "user-trash-symbolic", "Remove from the subflow library",
            lambda _b: self._on_delete(subflow))
        delete.add_css_class("error")
        if subflow.get("subflow_protected"):
            protected = Gtk.Label(label="Protected")
            protected.add_css_class("dim-label")
            protected.set_valign(Gtk.Align.CENTER)
            protected.set_tooltip_text(
                "The command engine and AI cannot open this subflow. You can "
                "still edit it here.")
            row.add_suffix(protected)
        for button in (open_button, export, delete):
            button.set_sensitive(not running)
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

    def _reload_library(self):
        """Re-read the app-level library after a file operation."""
        self.parent_window.subflows = load_library()
        self.refresh()
        rebuild = getattr(self.parent_window, "rebuild_list_box", None)
        if callable(rebuild):
            rebuild()

    def _show_error(self, heading, body):
        show = getattr(self.parent_window, "_show_error_dialog", None)
        if callable(show):
            show(heading, body, transient_for=self._dialog_parent())
        else:
            print(f"{heading}: {body}")

    def _toast(self, message):
        overlay = getattr(self.parent_window, "toast_overlay", None)
        if overlay is not None:
            overlay.add_toast(Adw.Toast.new(message))

    def _add(self, name):
        try:
            create_subflow(
                name, variables={},
                webdriver_config=getattr(
                    self.parent_window, "webdriver_config", None) or {})
        except Exception as exc:
            self._show_error("Could Not Create Subflow", str(exc))
            return False
        self._reload_library()
        return True

    def _delete(self, subflow):
        path = str(subflow.get("path") or "")
        if not path:
            return False
        try:
            delete_subflow(path)
        except Exception as exc:
            self._show_error("Could Not Remove Subflow", str(exc))
            return False
        self._reload_library()
        return True

    def _on_add(self, _button):
        if self.parent_window.is_running:
            return
        dialog = Adw.Window(transient_for=self._dialog_parent(), modal=True)
        close_on_escape(dialog)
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
            if self._add(name):
                dialog.close()

        create.connect("clicked", on_create)
        entry.connect("activate", on_create)
        dialog.present()

    def _on_open(self, subflow):
        # Protection only hides the subflow from the command engine and AI.
        # The user may always open and edit it from this library.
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
        if self.parent_window.is_running:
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
                self._delete(subflow)

        dialog.connect("response", on_response)
        dialog.present()

    def _on_import(self, _button):
        if self.parent_window.is_running:
            return

        def on_error(exc):
            self._toast("The file chooser could not be opened.")
            self._show_error("Could Not Choose a File", str(exc))

        file_dialogs.open_file(
            self._dialog_parent(),
            "Import Project as Subflow",
            filters=file_dialogs.project_filter(),
            on_picked=self._import_path,
            on_error=on_error,
        )

    def _import_path(self, path, **_kwargs):
        def on_imported(subflow):
            self._reload_library()
            self._toast(
                f'Imported subflow "{subflow.get("name") or "subflow"}".')

        importer = SubflowImporter(
            toast=self._toast,
            on_error=lambda heading, body: self._show_error(heading, body),
            on_imported=on_imported,
            prompt_extras=self._prompt_extras,
            import_file=import_subflow_file,
        )
        importer.start(path)

    def _prompt_extras(self, profile, subflows, on_choice):
        from webstudio.browser.ui.profile_prompt import prompt_bundle_extras

        prompt_bundle_extras(
            self.settings_window or self.parent_window,
            profile, subflows, on_choice)

    def _export(self, subflow, path):
        name = str(subflow.get("name") or "subflow")
        source = str(subflow.get("path") or "")
        if not source:
            return
        try:
            export_subflow(source, path)
        except Exception as exc:
            self._show_error(
                "Could Not Export Subflow",
                f"The subflow could not be written:\n\n{exc}")
            return
        self._toast(f'Exported subflow "{name}".')

    def _on_export(self, subflow):
        if self.parent_window.is_running:
            return
        name = str(subflow.get("name") or "subflow")

        def on_error(exc):
            self._toast("The file chooser could not be opened.")
            self._show_error("Could Not Choose a File", str(exc))

        def on_save(path):
            if not path.lower().endswith(".webstudio"):
                path += ".webstudio"
            self._export(subflow, path)

        file_dialogs.save_file(
            self._dialog_parent(),
            f"Export Subflow '{name}'",
            filters=file_dialogs.project_filter(),
            initial_name=name + ".webstudio",
            on_picked=on_save,
            on_error=on_error,
        )
