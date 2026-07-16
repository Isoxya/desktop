# -*- coding: utf-8 -*-
"""Popup for choosing a variable reference."""

import json
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, GLib

from webstudio import variables as variable_module
from webstudio.actions.ui.rows import _plain_row, _short
from webstudio.actions.ui.variable_dialog import AddOrEditVariableDialog
from webstudio.command_engine.builders import (
    variable_add_command, variable_edit_command,
)


def _accepts_value(value, allowed_types):
    if not allowed_types:
        return True
    if isinstance(value, allowed_types):
        return True
    # A secret is a string at run time, so a text/variable field can use it.
    return variable_module.is_secret(value) and str in allowed_types


class VariableSelectorPopup(Adw.Window):
    def __init__(self, parent_edit_dialog, allowed_types, on_variable_selected,
                 on_variable_created, top_level_only=False, multiple=False):
        super().__init__(transient_for=parent_edit_dialog, modal=True)
        self.edit_dialog = parent_edit_dialog
        self.allowed_types = allowed_types
        self.on_variable_selected = on_variable_selected
        self.on_variable_created = on_variable_created
        self.top_level_only = bool(top_level_only)
        self.multiple = bool(multiple)
        self.selected = []

        self.set_default_size(440, 520)
        self.set_title(
            "Select Variables" if self.multiple else "Select or Create Variable")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        content_box.set_margin_top(16)
        content_box.set_margin_bottom(20)
        content_box.set_margin_start(20)
        content_box.set_margin_end(20)

        create_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        
        self.var_type_dropdown = Gtk.DropDown.new(
            Gtk.StringList.new(list(variable_module.TYPE_MENU_LABELS)), None)
        self.var_type_dropdown.set_selected(0)
        self.var_type_dropdown.set_hexpand(True)

        add_var_btn = Gtk.Button(icon_name="list-add-symbolic")
        add_var_btn.set_tooltip_text("Add Variable")
        add_var_btn.add_css_class("suggested-action")
        add_var_btn.connect("clicked", self.on_create_clicked)

        create_box.append(self.var_type_dropdown)
        create_box.append(add_var_btn)
        content_box.append(create_box)

        sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        content_box.append(sep)

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Search variables, keys, or list items...")
        self.search_entry.connect("search-changed", self.on_search_changed)
        content_box.append(self.search_entry)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        
        self.list_box = Gtk.ListBox()
        self.list_box.add_css_class("boxed-list")
        scrolled.set_child(self.list_box)
        content_box.append(scrolled)

        self.add_selected_button = None
        if self.multiple:
            self.add_selected_button = Gtk.Button(label="Add Selected")
            self.add_selected_button.add_css_class("suggested-action")
            self.add_selected_button.set_sensitive(False)
            self.add_selected_button.connect("clicked", self._add_selected)
            content_box.append(self.add_selected_button)

        toolbar_view.set_content(content_box)
        self.populate_list("")

    def populate_list(self, filter_text):
        while child := self.list_box.get_first_child():
            self.list_box.remove(child)

        main_win = getattr(self.edit_dialog, "parent_window", None)
        variables = (main_win.variables
                     if main_win and hasattr(main_win, "variables") else {})
        filter_lower = filter_text.lower().strip()
        entries = (variables.items()
                   if self.top_level_only and isinstance(variables, dict)
                   else variable_module.walk(variables))

        for var_name, var_val in entries:
            is_valid_type = _accepts_value(var_val, self.allowed_types)
            haystack = f"{var_name} {_short(var_val)}".lower()
            if filter_lower and filter_lower not in haystack:
                continue

            row = _plain_row(
                title=f"@{var_name}",
                subtitle=(f"Type: {variable_module.type_label(var_val)} | "
                          f"Value: {_short(var_val)}")
                + ("" if is_valid_type else " (Incompatible Type)"),
            )
            row.set_activatable(is_valid_type)
            if not is_valid_type:
                row.set_sensitive(False)
            elif self.multiple:
                check = Gtk.CheckButton()
                check.set_active(var_name in self.selected)
                check.set_valign(Gtk.Align.CENTER)
                check.connect(
                    "toggled",
                    lambda button, name=var_name: self._toggle(name,
                                                               button.get_active()))
                row.add_suffix(check)
                row.connect(
                    "activated",
                    lambda _row, button=check: button.set_active(
                        not button.get_active()))
            else:
                row.connect("activated",
                            lambda r, name=var_name: self.on_chosen(name))
            self.list_box.append(row)

    def on_search_changed(self, entry):
        self.populate_list(entry.get_text())

    def _toggle(self, name, active):
        if active:
            if name not in self.selected:
                self.selected.append(name)
        elif name in self.selected:
            self.selected.remove(name)
        self._update_add_button()

    def _update_add_button(self):
        if self.add_selected_button is None:
            return
        count = len(self.selected)
        self.add_selected_button.set_label(
            f"Add Selected ({count})" if count else "Add Selected")
        self.add_selected_button.set_sensitive(bool(count))

    def _add_selected(self, _button):
        names = list(self.selected)
        self.selected = []
        for name in names:
            self.on_variable_selected(name)
        self.close()

    def _created(self, name, value):
        if self.on_variable_created:
            self.on_variable_created(name, value)
        if self.multiple:
            if name not in self.selected:
                self.selected.append(name)
            self.populate_list(self.search_entry.get_text())
            self._update_add_button()
            return
        if self.on_variable_selected:
            self.on_variable_selected(name)
        self.close()

    def on_create_clicked(self, button):
        t_idx = self.var_type_dropdown.get_selected()
        main_win = getattr(self.edit_dialog, "parent_window", None)

        # Only reachable from an editor dialog (blocked while locked), but the
        # command engine guards this path as well.
        if main_win is not None and main_win.refuse_edit():
            return

        if t_idx in [5, 6]:
            dialog = Gtk.FileDialog.new()
            dialog.set_title("Select File" if t_idx == 5 else "Select Folder")

            def on_dialog_finished(dlg, res):
                try:
                    file_or_dir = dlg.open_finish(res) if t_idx == 5 else dlg.select_folder_finish(res)
                    if file_or_dir:
                        path = file_or_dir.get_path()
                        base_name = os.path.basename(path)
                        var_name = "".join(c if c.isalnum() else "_" for c in base_name).lower()
                        if not var_name or var_name[0].isdigit():
                            var_name = f"var_{var_name}"

                        if main_win:
                            var_name = main_win._unique_var_name(var_name)
                            if not main_win.run_variable_command(
                                    variable_add_command(
                                        var_name,
                                        variable_module.type_from_menu(t_idx),
                                        path, path=var_name)):
                                return

                        self._created(var_name, path)
                except Exception as e:
                    print(f"Selection cancelled or failed: {e}")

            if t_idx == 5:
                dialog.open(self, None, on_dialog_finished)
            else:
                dialog.select_folder(self, None, on_dialog_finished)
            return

        def on_saved(old_name, new_name, val):
            if main_win:
                type_name = variable_module.type_from_menu(t_idx)
                if old_name and old_name in main_win.variables:
                    line = variable_edit_command(
                        old_name, val,
                        new_name if new_name != old_name else None)
                else:
                    line = variable_add_command(
                        new_name, type_name, val, path=new_name)
                if not main_win.run_variable_command(line):
                    return

            if not _accepts_value(val, self.allowed_types):
                dialog = Adw.MessageDialog(
                    transient_for=self,
                    heading="Incompatible Variable Type",
                    body=f"Created variable '@{new_name}' has type '{variable_module.type_label(val)}', which is not allowed for this field."
                )
                dialog.add_response("ok", "OK")
                dialog.present()
                return

            self._created(new_name, val)

        dialog = AddOrEditVariableDialog(
            parent=self,
            var_type_idx=t_idx,
            var_name="",
            var_val=None,
            on_saved=on_saved,
            name_exists=(lambda n: n in main_win.variables) if main_win else None,
        )
        dialog.present()

    def on_chosen(self, var_name):
        if self.on_variable_selected:
            self.on_variable_selected(var_name)
        self.close()
