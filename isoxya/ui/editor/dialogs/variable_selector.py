# -*- coding: utf-8 -*-
"""Popup for choosing a variable reference.

The popup uses the variables sidebar's content widget and tree renderer.  A
container expands and collapses exactly as it does in the sidebar, which keeps
the picker's hierarchy, type chips, previews, paging and empty state in sync
with the editor instead of maintaining a second flat list.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, GLib

from isoxya import variables as variable_module
from isoxya.ui.editor.dialogs.variable_dialog import AddOrEditVariableDialog
from isoxya.ui.panels.variables import VariablePanelMixin
from isoxya.ui.shell.errors import report_status_error, show_error_toast

from isoxya.ui.icons import Icon


def _accepts_value(value, allowed_types):
    if not allowed_types:
        return True
    if isinstance(value, allowed_types):
        return True
    # A secret is a string at run time, so a text/variable field can use it.
    return variable_module.is_secret(value) and str in allowed_types


class VariableSelectorPopup(VariablePanelMixin, Adw.Window):
    def __init__(self, parent_edit_dialog, allowed_types, on_variable_selected,
                 on_variable_created, top_level_only=False, multiple=False):
        Adw.Window.__init__(self, transient_for=parent_edit_dialog, modal=True)
        self.edit_dialog = parent_edit_dialog
        self.allowed_types = allowed_types
        self.on_variable_selected = on_variable_selected
        self.on_variable_created = on_variable_created
        self.top_level_only = bool(top_level_only)
        self.multiple = bool(multiple)
        self.selected = []

        # The shared sidebar content asks its host for the same state the main
        # window exposes.  Selection mode removes the editing controls while
        # keeping the nested tree and collapse buttons.
        self.variable_select_mode = True
        self.variable_top_level_only = self.top_level_only
        self.variable_drop_enabled = False
        self.is_running = False
        self.runtime_snapshot = None
        self.var_filter_text = ""
        self.collapsed_vars = set()
        self.seen_var_paths = set()
        self.var_row_widgets = {}
        self._var_search_source = None
        self._row_checks = {}
        self._syncing_checks = False

        main_win = getattr(self.edit_dialog, "parent_window", None)
        self.ui_preferences = getattr(main_win, "ui_preferences", None)

        self.set_default_size(440, 520)
        self.set_title(
            "Select Variables" if self.multiple else "Select or Create Variable")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        self.add_selected_button = None
        if self.multiple:
            selection_bar = Gtk.Box(
                orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            selection_bar.set_margin_top(8)
            selection_bar.set_margin_bottom(8)
            selection_bar.set_margin_start(12)
            selection_bar.set_margin_end(12)

            self.add_selected_button = Gtk.Button(label="Add Selected")
            self.add_selected_button.add_css_class("suggested-action")
            self.add_selected_button.set_sensitive(False)
            self.add_selected_button.set_hexpand(True)
            self.add_selected_button.connect("clicked", self._add_selected)
            selection_bar.append(self.add_selected_button)
            toolbar_view.add_bottom_bar(selection_bar)

        toolbar_view.set_content(self.create_variables_content_widget())
        self.rebuild_var_list()
        self.connect("close-request", self._on_close_request)

    def _on_close_request(self, *_args):
        source = getattr(self, "_var_search_source", None)
        if source is not None:
            GLib.source_remove(source)
            self._var_search_source = None
        self._row_checks.clear()
        return False

    def rebuild_var_list(self, animate=False):
        # Check widgets belong to rows that are about to be destroyed.  Paths
        # that are no longer visible are rebuilt from ``selected``.
        self._row_checks.clear()
        VariablePanelMixin.rebuild_var_list(self, animate=animate)

    @property
    def variables(self):
        main_win = getattr(self.edit_dialog, "parent_window", None)
        variables = getattr(main_win, "variables", None)
        return variables if isinstance(variables, dict) else {}

    def edits_locked(self):
        # Picking is a read operation, so a locked project still exposes the
        # full hierarchy.
        return False

    def refuse_edit(self):
        # The picker never edits project data directly.  Creating a variable
        # goes through the main window's command engine.
        return True

    def open_edit_variable_dialog(self, key, val, parent_container=None,
                                  segments=None):
        """A row activation selects the variable instead of editing it."""
        if not _accepts_value(val, self.allowed_types):
            return
        parts = list(segments or []) + [key]
        self.on_chosen(variable_module.format_path(parts))

    def configure_variable_row(self, row, path, value):
        """Add picker-only controls to a row built by the sidebar renderer."""
        if not _accepts_value(value, self.allowed_types):
            row.set_activatable(False)
            reason = (
                f"{variable_module.type_label(value)} variables cannot be "
                "used for this field")
            row.set_tooltip_text(reason)
            warning = Gtk.Image.new_from_icon_name(Icon.WARNING)
            warning.set_valign(Gtk.Align.CENTER)
            warning.set_tooltip_text(reason)
            row.add_suffix(warning)
            return

        if not self.multiple:
            return

        check = Gtk.CheckButton()
        check.set_active(path in self.selected)
        check.set_valign(Gtk.Align.CENTER)
        check.set_tooltip_text("Include this variable")
        check.connect("toggled", self._on_check_toggled, path)
        self._row_checks[path] = check
        row.add_suffix(check)

    def _on_check_toggled(self, button, path):
        if self._syncing_checks:
            return
        self._toggle(path, button.get_active())

    def _toggle(self, path, active):
        if active:
            if path not in self.selected:
                self.selected.append(path)
        elif path in self.selected:
            self.selected.remove(path)

        check = self._row_checks.get(path)
        if check is not None and check.get_active() != active:
            self._syncing_checks = True
            try:
                check.set_active(active)
            finally:
                self._syncing_checks = False
        self._update_add_button()

    def _update_add_button(self):
        if self.add_selected_button is None:
            return
        count = len(self.selected)
        self.add_selected_button.set_label(
            f"Add Selected ({count})" if count else "Add Selected")
        self.add_selected_button.set_sensitive(bool(count))

    def _add_selected(self, _button):
        paths = list(self.selected)
        self.selected = []
        for path in paths:
            self.on_variable_selected(path)
        self.close()

    def _created(self, name, value):
        if self.on_variable_created:
            self.on_variable_created(name, value)
        if self.multiple:
            if name not in self.selected:
                self.selected.append(name)
            self.rebuild_var_list(animate=True)
            self._update_add_button()
            return
        if self.on_variable_selected:
            self.on_variable_selected(name)
        self.close()

    def on_add_variable_clicked(self, button):
        main_win = getattr(self.edit_dialog, "parent_window", None)

        # Only reachable from an editor dialog (blocked while locked), but the
        # command engine guards this path as well.
        if main_win is not None and main_win.refuse_edit():
            return

        def on_saved(old_name, new_name, val, type_name):
            if main_win:
                if old_name and old_name in main_win.variables:
                    from isoxya.command_engine.handlers.variables import (
                        replace_variable_value,
                    )
                    from isoxya.app.session import command_target
                    try:
                        replace_variable_value(
                            command_target(main_win), old_name, val,
                            new_name if new_name != old_name else None)
                    except Exception as exc:
                        show_error_toast(main_win, str(exc))
                        return
                elif not main_win.run_variable_insert(
                        new_name, type_name, val):
                    return

            if not _accepts_value(val, self.allowed_types):
                self.rebuild_var_list(animate=True)
                body = (f"Created variable '@{new_name}' has type "
                        f"'{variable_module.type_label(val)}', which is not "
                        "allowed for this field.")
                report_status_error(
                    self, body, heading="Incompatible Variable Type")
                dialog = Adw.MessageDialog(
                    transient_for=self,
                    heading="Incompatible Variable Type",
                    body=body,
                )
                dialog.add_response("ok", "OK")
                dialog.present()
                return

            self._created(new_name, val)

        dialog = AddOrEditVariableDialog(
            parent=self,
            var_type_idx=variable_module.menu_index_for_types(
                self.allowed_types),
            var_name="",
            var_val=None,
            on_saved_type=on_saved,
            name_exists=(lambda n: n in main_win.variables) if main_win else None,
            allow_type_change=True,
        )
        dialog.present()

    def on_chosen(self, var_name):
        if self.multiple:
            self._toggle(var_name, var_name not in self.selected)
            return
        if self.on_variable_selected:
            self.on_variable_selected(var_name)
        self.close()
