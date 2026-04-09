# -*- coding: utf-8 -*-
import os
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Pango", "1.0")

from gi.repository import Gtk, Adw, Pango, Gdk, GLib

from webstudio.actions.catalog import SINGLE_ELEMENT_ACTIONS
from webstudio.utils.helpers import split_var_path, walk_path

# Shown in the model dropdown when the AI settings do not know any model yet.
NO_MODEL_LABEL = "No model yet — choose one in AI Settings"


def _plain_row(title="", subtitle=""):
    """ActionRow whose title/subtitle are shown literally (values may contain < > &)."""
    row = Adw.ActionRow(title=title, subtitle=subtitle)
    row.set_use_markup(False)
    return row

def _short(value, limit=80):
    text = str(value)
    return text if len(text) <= limit else text[:limit - 3] + "..."


class VariableSelectorPopup(Adw.Window):
    def __init__(self, parent_edit_dialog, allowed_types, on_variable_selected, on_variable_created):
        super().__init__(transient_for=parent_edit_dialog, modal=True)
        self.edit_dialog = parent_edit_dialog
        self.allowed_types = allowed_types
        self.on_variable_selected = on_variable_selected
        self.on_variable_created = on_variable_created

        self.set_default_size(440, 520)
        self.set_title("Select or Create Variable")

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
        
        self.var_type_dropdown = Gtk.DropDown.new(Gtk.StringList.new(["String", "Int", "Boolean", "List", "Dictionary", "File", "Folder"]), None)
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

        toolbar_view.set_content(content_box)
        self.populate_list("")

    def populate_list(self, filter_text):
        while child := self.list_box.get_first_child():
            self.list_box.remove(child)

        main_win = getattr(self.edit_dialog, "parent_window", None)
        variables = main_win.variables if main_win and hasattr(main_win, "variables") else {}
        filter_lower = filter_text.lower().strip()

        for var_name, var_val in variables.items():
            v_type = type(var_val)
            is_valid_type = True
            if self.allowed_types:
                is_valid_type = isinstance(var_val, self.allowed_types)

            show_main = True
            if filter_lower and filter_lower not in var_name.lower():
                if not isinstance(var_val, (dict, list)):
                    show_main = False
                elif isinstance(var_val, dict) and not any(filter_lower in str(k).lower() for k in var_val.keys()):
                    show_main = False
                elif isinstance(var_val, list) and not any(filter_lower in str(item).lower() for item in var_val):
                    show_main = False

            if show_main:
                row = _plain_row(
                    title=f"@{var_name}", 
                    subtitle=f"Type: {v_type.__name__} | Value: {_short(var_val)}" + ("" if is_valid_type else " (Incompatible Type)")
                )
                row.set_activatable(is_valid_type)
                if not is_valid_type:
                    row.set_sensitive(False)
                else:
                    row.connect("activated", lambda r, name=var_name: self.on_chosen(name))
                self.list_box.append(row)

            if isinstance(var_val, dict):
                for dict_key, dict_val in var_val.items():
                    sub_str = f"@{var_name}['{dict_key}']"
                    if filter_lower and filter_lower not in sub_str.lower() and filter_lower not in var_name.lower():
                        continue

                    sub_type = type(dict_val)
                    is_valid_sub = True
                    if self.allowed_types:
                        is_valid_sub = isinstance(dict_val, self.allowed_types)

                    sub_row = _plain_row(
                        title=sub_str,
                        subtitle=f"Dictionary Item | Type: {sub_type.__name__} | Value: {_short(dict_val)}" + ("" if is_valid_sub else " (Incompatible Type)")
                    )
                    sub_row.set_activatable(is_valid_sub)
                    if not is_valid_sub:
                        sub_row.set_sensitive(False)
                    else:
                        sub_row.connect("activated", lambda r, s=sub_str: self.on_chosen(s))
                    self.list_box.append(sub_row)

            elif isinstance(var_val, list):
                for idx, list_val in enumerate(var_val):
                    sub_str = f"@{var_name}[{idx}]"
                    if filter_lower and filter_lower not in sub_str.lower() and filter_lower not in var_name.lower():
                        continue

                    sub_type = type(list_val)
                    is_valid_sub = True
                    if self.allowed_types:
                        is_valid_sub = isinstance(list_val, self.allowed_types)

                    sub_row = _plain_row(
                        title=sub_str,
                        subtitle=f"List Item | Type: {sub_type.__name__} | Value: {_short(list_val)}" + ("" if is_valid_sub else " (Incompatible Type)")
                    )
                    sub_row.set_activatable(is_valid_sub)
                    if not is_valid_sub:
                        sub_row.set_sensitive(False)
                    else:
                        sub_row.connect("activated", lambda r, s=sub_str: self.on_chosen(s))
                    self.list_box.append(sub_row)

    def on_search_changed(self, entry):
        self.populate_list(entry.get_text())

    def on_create_clicked(self, button):
        t_idx = self.var_type_dropdown.get_selected()
        main_win = getattr(self.edit_dialog, "parent_window", None)

        # Only reachable from an editor dialog (blocked while locked), but this
        # path mutates project variables directly, so refuse here too.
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
                            main_win.push_undo_state()
                            main_win.variables[var_name] = path
                            main_win.runtime_variables = dict(main_win.variables)
                            main_win.rebuild_var_list(animate=True)
                            main_win.save_app_state()

                        if self.on_variable_created:
                            self.on_variable_created(var_name, path)
                        if self.on_variable_selected:
                            self.on_variable_selected(var_name)
                        self.close()
                except Exception as e:
                    print(f"Selection cancelled or failed: {e}")

            if t_idx == 5:
                dialog.open(self, None, on_dialog_finished)
            else:
                dialog.select_folder(self, None, on_dialog_finished)
            return

        def on_saved(old_name, new_name, val):
            if main_win:
                main_win.push_undo_state()
                if old_name and old_name in main_win.variables:
                    del main_win.variables[old_name]
                main_win.variables[new_name] = val
                main_win.runtime_variables = dict(main_win.variables)
                main_win.rebuild_var_list(animate=True)
                main_win.save_app_state()
            
            if self.allowed_types and not isinstance(val, self.allowed_types):
                dialog = Adw.MessageDialog(
                    transient_for=self,
                    heading="Incompatible Variable Type",
                    body=f"Created variable '@{new_name}' has type '{type(val).__name__}', which is not allowed for this field."
                )
                dialog.add_response("ok", "OK")
                dialog.present()
                return

            if self.on_variable_created:
                self.on_variable_created(new_name, val)
            if self.on_variable_selected:
                self.on_variable_selected(new_name)
            self.close()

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


class AddOrEditVariableDialog(Adw.Window):
    def __init__(self, parent, var_type_idx, var_name="", var_val=None, on_saved=None, is_container_item=False, name_exists=None):
        super().__init__(transient_for=parent, modal=True)
        self.old_name = var_name
        self.on_saved = on_saved
        self.var_type_idx = var_type_idx
        self.is_container_item = is_container_item
        # Callable that reports whether a name would overwrite a sibling.
        self.name_exists = name_exists
        
        type_names = ["String", "Int", "Boolean", "List", "Dictionary", "File", "Folder"]
        type_label = type_names[var_type_idx] if 0 <= var_type_idx < len(type_names) else "Variable"
        
        mode_str = f"Edit Variable ({type_label})" if var_name or is_container_item else f"Add New {type_label} Variable"
        self.set_default_size(460, 420)
        self.set_title(mode_str)

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        content_box.set_margin_top(20)
        content_box.set_margin_bottom(20)
        content_box.set_margin_start(20)
        content_box.set_margin_end(20)
        
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_child(content_box)
        toolbar_view.set_content(scrolled)

        lbl_name = Gtk.Label(label="Variable Name (string):")
        lbl_name.set_halign(Gtk.Align.START)
        content_box.append(lbl_name)

        self.name_entry = Gtk.Entry()
        self.name_entry.set_placeholder_text("(string)")
        self.name_entry.set_text(var_name)
        content_box.append(self.name_entry)

        if var_type_idx == 0:  # String
            lbl_val = Gtk.Label(label="String Value:")
            lbl_val.set_halign(Gtk.Align.START)
            content_box.append(lbl_val)
            self.val_entry = Gtk.Entry()
            self.val_entry.set_placeholder_text("(string)")
            self.val_entry.set_text(str(var_val) if var_val is not None else "")
            content_box.append(self.val_entry)

        elif var_type_idx == 1:  # Int
            lbl_val = Gtk.Label(label="Integer Value:")
            lbl_val.set_halign(Gtk.Align.START)
            content_box.append(lbl_val)
            self.val_entry = Gtk.Entry()
            self.val_entry.set_placeholder_text("(int)")
            self.val_entry.set_text(str(var_val) if var_val is not None else "")
            content_box.append(self.val_entry)

        elif var_type_idx == 2:  # Boolean
            lbl_val = Gtk.Label(label="Boolean Value:")
            lbl_val.set_halign(Gtk.Align.START)
            content_box.append(lbl_val)
            
            bool_options = ["True", "False"]
            self.bool_dropdown = Gtk.DropDown.new(Gtk.StringList.new(bool_options), None)
            if isinstance(var_val, bool):
                self.bool_dropdown.set_selected(0 if var_val else 1)
            else:
                self.bool_dropdown.set_selected(0)
            content_box.append(self.bool_dropdown)

        elif var_type_idx == 3:  # List
            lbl_val = Gtk.Label(label="List Items:")
            lbl_val.set_halign(Gtk.Align.START)
            content_box.append(lbl_val)

            self.list_rows_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            content_box.append(self.list_rows_container)

            add_list_row_btn = Gtk.Button(icon_name="list-add-symbolic")
            add_list_row_btn.set_tooltip_text("Add Item")
            add_list_row_btn.set_halign(Gtk.Align.START)
            add_list_row_btn.connect("clicked", lambda b: self.add_list_row(""))
            content_box.append(add_list_row_btn)

            self.list_row_entries = []
            if isinstance(var_val, list):
                for item in var_val:
                    self.add_list_row(str(item))
            elif var_val is not None:
                self.add_list_row(str(var_val))
            if not self.list_row_entries:
                self.add_list_row("")

        elif var_type_idx == 4:  # Dictionary
            lbl_val = Gtk.Label(label="Dictionary Key-Value Pairs:")
            lbl_val.set_halign(Gtk.Align.START)
            content_box.append(lbl_val)

            self.dict_rows_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            content_box.append(self.dict_rows_container)

            add_dict_row_btn = Gtk.Button(icon_name="list-add-symbolic")
            add_dict_row_btn.set_tooltip_text("Add Key-Value Pair")
            add_dict_row_btn.set_halign(Gtk.Align.START)
            add_dict_row_btn.connect("clicked", lambda b: self.add_dict_row("", ""))
            content_box.append(add_dict_row_btn)

            self.dict_row_entries = []
            if isinstance(var_val, dict):
                for k, v in var_val.items():
                    self.add_dict_row(str(k), str(v))
            if not self.dict_row_entries:
                self.add_dict_row("", "")

        elif var_type_idx in [5, 6]:  # File or Folder
            lbl_val = Gtk.Label(label="File Path:" if var_type_idx == 5 else "Folder Path:")
            lbl_val.set_halign(Gtk.Align.START)
            content_box.append(lbl_val)

            val_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            self.val_entry = Gtk.Entry()
            self.val_entry.set_text(str(var_val) if var_val else "")
            self.val_entry.set_hexpand(True)
            self.val_entry.set_editable(False)
            val_box.append(self.val_entry)

            browse_btn = Gtk.Button(label="Browse...")
            browse_btn.connect("clicked", self.on_browse_clicked)
            val_box.append(browse_btn)
            content_box.append(val_box)

        save_btn = Gtk.Button(label="Save Variable")
        save_btn.add_css_class("suggested-action")
        save_btn.add_css_class("pill")
        save_btn.set_margin_top(12)
        save_btn.connect("clicked", self.on_save_clicked)
        content_box.append(save_btn)

    def on_browse_clicked(self, button):
        dialog = Gtk.FileDialog.new()
        if self.var_type_idx == 5:
            dialog.set_title("Select File")
            dialog.open(self, None, lambda s, res: self.on_file_selected(dialog, res))
        else:
            dialog.set_title("Select Folder")
            dialog.select_folder(self, None, lambda s, res: self.on_folder_selected(dialog, res))

    def on_file_selected(self, dialog, result):
        try:
            file = dialog.open_finish(result)
            if file:
                self.val_entry.set_text(file.get_path())
        except Exception as e:
            print(f"File select failed: {e}")

    def on_folder_selected(self, dialog, result):
        try:
            folder = dialog.select_folder_finish(result)
            if folder:
                self.val_entry.set_text(folder.get_path())
        except Exception as e:
            print(f"Folder select failed: {e}")

    def add_list_row(self, item_str):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        entry = Gtk.Entry()
        entry.set_placeholder_text("(string, int, float, bool) or @variable")
        entry.set_text(item_str)
        entry.set_hexpand(True)

        del_btn = Gtk.Button(icon_name="user-trash-symbolic")
        del_btn.add_css_class("flat")
        del_btn.connect("clicked", lambda b, r=row, ent=entry: (self.list_rows_container.remove(r), self.list_row_entries.remove(ent)))

        row.append(entry)
        row.append(del_btn)
        self.list_rows_container.append(row)
        self.list_row_entries.append(entry)

    def add_dict_row(self, key_str, val_str):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        k_entry = Gtk.Entry()
        k_entry.set_placeholder_text("(string)")
        k_entry.set_text(key_str)
        k_entry.set_hexpand(True)

        v_entry = Gtk.Entry()
        v_entry.set_placeholder_text("(string, int, float, bool, list, dict) or @variable")
        v_entry.set_text(val_str)
        v_entry.set_hexpand(True)

        del_btn = Gtk.Button(icon_name="user-trash-symbolic")
        del_btn.add_css_class("flat")
        del_btn.connect("clicked", lambda b, r=row, entries=(k_entry, v_entry): (self.dict_rows_container.remove(r), self.dict_row_entries.remove(entries)))

        row.append(k_entry)
        row.append(v_entry)
        row.append(del_btn)

        self.dict_rows_container.append(row)
        self.dict_row_entries.append((k_entry, v_entry))

    def on_save_clicked(self, button):
        name = self.name_entry.get_text().strip()
        if not name and not self.is_container_item:
            return

        # Adding/renaming onto an existing sibling would silently destroy it.
        if name and name != self.old_name and self.name_exists and self.name_exists(name):
            dialog = Adw.MessageDialog(
                transient_for=self,
                heading="Name Already Exists",
                body=f"'{name}' already exists here. Choose a different name instead of overwriting it.",
            )
            dialog.add_response("ok", "OK")
            dialog.present()
            return

        try:
            if self.var_type_idx == 0:  # String
                parsed_val = str(self.val_entry.get_text())
            elif self.var_type_idx == 1:  # Int
                parsed_val = int(self.val_entry.get_text().strip())
            elif self.var_type_idx == 2:  # Boolean
                parsed_val = (self.bool_dropdown.get_selected() == 0)
            elif self.var_type_idx == 3:  # List
                parsed_val = []
                for entry in self.list_row_entries:
                    txt = entry.get_text().strip()
                    if txt:
                        if txt.lower() == "true":
                            val = True
                        elif txt.lower() == "false":
                            val = False
                        else:
                            try:
                                if "." in txt:
                                    val = float(txt)
                                else:
                                    val = int(txt)
                            except ValueError:
                                val = txt
                        parsed_val.append(val)
            elif self.var_type_idx == 4:  # Dictionary
                parsed_val = {}
                for k_ent, v_ent in self.dict_row_entries:
                    k = k_ent.get_text().strip()
                    if k:
                        v_raw = v_ent.get_text().strip()
                        if v_raw.lower() == "true":
                            v = True
                        elif v_raw.lower() == "false":
                            v = False
                        else:
                            try:
                                if "." in v_raw:
                                    v = float(v_raw)
                                else:
                                    v = int(v_raw)
                            except ValueError:
                                v = v_raw
                        parsed_val[k] = v
            elif self.var_type_idx in [5, 6]:  # File or Folder
                parsed_val = str(self.val_entry.get_text())
            else:
                parsed_val = ""

            if self.on_saved:
                self.on_saved(self.old_name, name, parsed_val)
            self.close()
        except Exception as e:
            dialog = Adw.MessageDialog(
                transient_for=self,
                heading="Invalid Format",
                body=f"Failed to parse variable value: {e}"
            )
            dialog.add_response("ok", "OK")
            dialog.present()


class EditActionDialog(Adw.Window):
    def __init__(self, parent, action_item, on_saved, is_new=False):
        super().__init__(transient_for=parent, modal=True)
        self.parent_window = parent
        self.action_item = action_item
        self.on_saved = on_saved
        self.is_new = is_new

        self.set_default_size(520, -1)
        self.set_size_request(520, 200)
        self.set_title(f"{'Configure & Add' if is_new else 'Configure'}: {action_item['name']}")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        content_box.set_margin_top(20)
        content_box.set_margin_bottom(20)
        content_box.set_margin_start(20)
        content_box.set_margin_end(20)
        content_box.set_vexpand(False)
        
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(content_box)
        scrolled.set_vexpand(True)
        scrolled.set_max_content_height(550)
        scrolled.set_propagate_natural_height(True)
        toolbar_view.set_content(scrolled)

        self.entries = {}
        self.variable_buttons = {}
        name = action_item["name"]
        
        single_element_actions = SINGLE_ELEMENT_ACTIONS

        def add_entry(key, label_text, default_text="", expected_type=str):
            lbl = Gtk.Label(label=label_text)
            lbl.set_halign(Gtk.Align.START)
            content_box.append(lbl)

            entry = Gtk.Entry()
            entry.set_text("" if is_new else default_text)
            entry.set_hexpand(True)

            if isinstance(expected_type, tuple):
                type_names_list = []
                for t in expected_type:
                    if t == int: type_names_list.append("int")
                    elif t == float: type_names_list.append("float")
                    elif t == str: type_names_list.append("string")
                    elif t == bool: type_names_list.append("bool")
                    elif t == dict: type_names_list.append("dict")
                    elif t == list: type_names_list.append("list")
                p_text = f"({', '.join(type_names_list)}) or @variable"
            else:
                tname = "string"
                if expected_type == int: tname = "int"
                elif expected_type == float: tname = "float"
                elif expected_type == bool: tname = "bool"
                elif expected_type == dict: tname = "dict"
                elif expected_type == list: tname = "list"
                p_text = f"({tname}) or @variable"

            entry.set_placeholder_text(p_text)
            content_box.append(entry)

            self.entries[key] = (entry, expected_type)

        def add_variable_button(key, label_text, allowed_types=None, current_val=""):
            lbl = Gtk.Label(label=label_text)
            lbl.set_halign(Gtk.Align.START)
            content_box.append(lbl)

            clean_val = current_val.strip()
            if clean_val.startswith("@@"):
                clean_val = clean_val.lstrip("@")
            
            btn_label = clean_val if clean_val else "Select variable..."
            if clean_val and not clean_val.startswith("@"):
                btn_label = f"@{clean_val}"

            btn = Gtk.Button(label=btn_label)
            btn.set_halign(Gtk.Align.FILL)
            btn.connect("clicked", lambda b, k=key, t=allowed_types: self.open_variable_selector(k, t))
            content_box.append(btn)

            stored_val = clean_val.lstrip("@") if clean_val else None
            self.variable_buttons[key] = (btn, stored_val, allowed_types)

        if name == "Comment / Note":
            lbl_comm = Gtk.Label(label="Note / Documentation Text:")
            lbl_comm.set_halign(Gtk.Align.START)
            content_box.append(lbl_comm)

            self.comment_entry = Gtk.TextView()
            self.comment_entry.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            self.comment_entry.set_monospace(True)
            self.comment_entry.get_buffer().set_text("" if is_new else action_item.get("param", ""))
            
            comm_scrolled = Gtk.ScrolledWindow()
            comm_scrolled.set_child(self.comment_entry)
            comm_scrolled.set_size_request(-1, 150)
            comm_scrolled.add_css_class("code-editor-frame")
            content_box.append(comm_scrolled)

        elif name == "Run Python Code":
            lbl_py = Gtk.Label(label="Python Code (access workflow variables via variables['var_name']):")
            lbl_py.set_halign(Gtk.Align.START)
            content_box.append(lbl_py)

            self.python_entry = Gtk.TextView()
            self.python_entry.set_wrap_mode(Gtk.WrapMode.NONE)
            self.python_entry.set_monospace(True)
            self.python_entry.get_buffer().set_text("" if is_new else action_item.get("param", ""))

            py_scrolled = Gtk.ScrolledWindow()
            py_scrolled.set_child(self.python_entry)
            py_scrolled.set_size_request(-1, 240)
            py_scrolled.add_css_class("code-editor-frame")
            content_box.append(py_scrolled)

        elif name == "Execute JavaScript":
            lbl_js = Gtk.Label(label="JavaScript Code Snippet:")
            lbl_js.set_halign(Gtk.Align.START)
            content_box.append(lbl_js)

            self.js_entry = Gtk.TextView()
            self.js_entry.set_wrap_mode(Gtk.WrapMode.NONE)
            self.js_entry.set_monospace(True)
            self.js_entry.get_buffer().set_text("" if is_new else action_item.get("param", ""))

            js_scrolled = Gtk.ScrolledWindow()
            js_scrolled.set_child(self.js_entry)
            js_scrolled.set_size_request(-1, 200)
            js_scrolled.add_css_class("code-editor-frame")
            content_box.append(js_scrolled)

        elif name == "Run Shell Command / Script":
            lbl_sh = Gtk.Label(label="Shell Command / Script (e.g. python3 script.py):")
            lbl_sh.set_halign(Gtk.Align.START)
            content_box.append(lbl_sh)

            self.shell_entry = Gtk.TextView()
            self.shell_entry.set_wrap_mode(Gtk.WrapMode.NONE)
            self.shell_entry.set_monospace(True)
            self.shell_entry.get_buffer().set_text("" if is_new else action_item.get("param", ""))

            sh_scrolled = Gtk.ScrolledWindow()
            sh_scrolled.set_child(self.shell_entry)
            sh_scrolled.set_size_request(-1, 140)
            sh_scrolled.add_css_class("code-editor-frame")
            content_box.append(sh_scrolled)

            add_variable_button("attr", "Save Output into Variable Name (string):", allowed_types=(str,), current_val="" if is_new else action_item.get("attr", ""))

        elif name == "RegEx Match / Extract":
            add_entry("param", "Regular Expression Pattern (or @variable):", action_item.get("param", ""), str)
            add_entry("selector", "Input Text String (or @variable):", action_item.get("selector", ""), str)
            add_entry("extra", "Capture Group Index (Integer, default 0 or 1):", action_item.get("extra", ""), (int, str))
            add_variable_button("attr", "Save Match Result into Variable Name (string):", allowed_types=(str,), current_val="" if is_new else action_item.get("attr", ""))

        elif name == "User Prompt / Ask for User Input":
            add_entry("param", "Prompt Title / Question:", action_item.get("param", ""), str)
            add_variable_button("attr", "Save User Answer into Variable Name (string):", allowed_types=(str,), current_val="" if is_new else action_item.get("attr", ""))

        elif name == "API Call":
            lbl_m = Gtk.Label(label="HTTP Method:")
            lbl_m.set_halign(Gtk.Align.START)
            content_box.append(lbl_m)

            self.methods_list = ["GET", "POST", "PUT", "DELETE"]
            self.method_dropdown = Gtk.DropDown.new(Gtk.StringList.new(self.methods_list), None)
            curr_method = action_item.get("by", "GET")
            try:
                self.method_dropdown.set_selected(self.methods_list.index(curr_method))
            except ValueError:
                self.method_dropdown.set_selected(0)
            content_box.append(self.method_dropdown)

            add_entry("param", "Request URL (or @variable):", action_item.get("param", ""), str)
            add_entry("extra", "Headers (JSON format or Key:Value):", action_item.get("extra", ""), str)
            add_entry("selector", "Request Body (JSON string or form data):", action_item.get("selector", ""), str)
            add_variable_button("attr", "Save Response into Variable Name (str, dict, list):", allowed_types=(str, dict, list), current_val="" if is_new else action_item.get("attr", ""))

        elif name == "Prompt AI":
            from webstudio.ai import PROVIDERS

            ai_cfg = dict(getattr(self.parent_window, "ai_config", None) or {})

            # -- provider and model ----------------------------------------- #
            ai_group = Adw.PreferencesGroup()
            ai_group.set_title("AI")
            ai_group.set_description(
                "The provider and the model come from AI Settings. "
                "Pick a different one here to override them for this action.")

            self.ai_providers = list(PROVIDERS.keys())
            provider_labels = [PROVIDERS[p]["label"] for p in self.ai_providers]
            self.ai_provider_row = Adw.ComboRow(title="Provider")
            self.ai_provider_row.set_model(Gtk.StringList.new(provider_labels))
            saved_provider = str(action_item.get("by") or ai_cfg.get("provider")
                                 or self.ai_providers[0])
            try:
                self.ai_provider_row.set_selected(
                    self.ai_providers.index(saved_provider))
            except ValueError:
                self.ai_provider_row.set_selected(0)
            ai_group.add(self.ai_provider_row)

            self.ai_model_row = Adw.ComboRow(title="Model")
            self._refresh_ai_models(action_item.get("extra") or ai_cfg.get("model") or "")
            ai_group.add(self.ai_model_row)

            settings_btn = Gtk.Button(label="AI Settings…")
            settings_btn.set_valign(Gtk.Align.CENTER)
            settings_btn.add_css_class("flat")
            settings_btn.set_tooltip_text(
                "Provider, model and the options sent with every request")
            settings_btn.connect("clicked", self.on_open_ai_settings)
            ai_group.set_header_suffix(settings_btn)

            content_box.append(ai_group)

            # -- prompt -------------------------------------------------------- #
            prompt_group = Adw.PreferencesGroup()

            self.ai_prompt_entry = Gtk.TextView()
            self.ai_prompt_entry.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            self.ai_prompt_entry.set_top_margin(8)
            self.ai_prompt_entry.set_bottom_margin(8)
            self.ai_prompt_entry.set_left_margin(8)
            self.ai_prompt_entry.set_right_margin(8)
            self.ai_prompt_entry.get_buffer().set_text(
                "" if is_new else action_item.get("param", ""))

            prompt_scrolled = Gtk.ScrolledWindow()
            prompt_scrolled.set_child(self.ai_prompt_entry)
            prompt_scrolled.set_size_request(-1, 150)
            prompt_scrolled.add_css_class("code-editor-frame")

            prompt_row = Adw.ExpanderRow(title="Prompt")
            prompt_row.set_subtitle(
                "Write @variable to insert the value of a variable into the prompt.")
            prompt_row.set_expanded(True)
            prompt_row.set_child(prompt_scrolled)
            prompt_group.add(prompt_row)

            content_box.append(prompt_group)

            # -- attachments --------------------------------------------------- #
            self.ai_content_box = content_box
            self.ai_attachments = []
            for attached in (action_item.get("files") or []):
                clean = str(attached).lstrip("@")
                if clean:
                    self.ai_attachments.append(clean)
            self._rebuild_attachment_rows()

            # -- output -------------------------------------------------------- #
            out_group = Adw.PreferencesGroup()
            out_group.set_title("Output")
            out_group.set_description("The variable the answer is written to.")

            out_row = Adw.ActionRow(title="Save the answer into")
            out_row.set_use_markup(False)

            clean_attr = str(action_item.get("attr") or "").strip().lstrip("@")
            var_btn = Gtk.Button(label=f"@{clean_attr}" if clean_attr else "Select variable…")
            var_btn.set_valign(Gtk.Align.CENTER)
            var_btn.add_css_class("flat")
            var_btn.connect("clicked", lambda b: self.open_variable_selector("attr", (str,)))
            out_row.add_suffix(var_btn)
            out_group.add(out_row)

            content_box.append(out_group)

            # The variable picker is shared with the other actions: the save
            # path and the type check both read it from ``variable_buttons``.
            self.variable_buttons["attr"] = (var_btn, clean_attr or None, (str,))

        elif name == "Extract Fields with AI":
            from webstudio.ai import PROVIDERS, format_field_lines, parse_field_lines

            ai_cfg = dict(getattr(self.parent_window, "ai_config", None) or {})

            # -- provider and model ----------------------------------------- #
            ai_group = Adw.PreferencesGroup()
            ai_group.set_title("AI")
            ai_group.set_description(
                "The provider and the model come from AI Settings. "
                "Pick a different one here to override them for this action.")

            self.ai_providers = list(PROVIDERS.keys())
            provider_labels = [PROVIDERS[p]["label"] for p in self.ai_providers]
            self.ai_provider_row = Adw.ComboRow(title="Provider")
            self.ai_provider_row.set_model(Gtk.StringList.new(provider_labels))
            saved_provider = str(action_item.get("by") or ai_cfg.get("provider")
                                 or self.ai_providers[0])
            try:
                self.ai_provider_row.set_selected(
                    self.ai_providers.index(saved_provider))
            except ValueError:
                self.ai_provider_row.set_selected(0)
            ai_group.add(self.ai_provider_row)

            self.ai_model_row = Adw.ComboRow(title="Model")
            self._refresh_ai_models(action_item.get("extra") or ai_cfg.get("model") or "")
            ai_group.add(self.ai_model_row)

            settings_btn = Gtk.Button(label="AI Settings…")
            settings_btn.set_valign(Gtk.Align.CENTER)
            settings_btn.add_css_class("flat")
            settings_btn.set_tooltip_text(
                "Provider, model and the options sent with every request")
            settings_btn.connect("clicked", self.on_open_ai_settings)
            ai_group.set_header_suffix(settings_btn)

            content_box.append(ai_group)

            # -- content ------------------------------------------------------- #
            content_group = Adw.PreferencesGroup()
            content_group.set_title("Content")
            content_group.set_description("What the model should read.")

            self.ex_sources = ["page", "html", "shot", "variable"]
            self.ex_source_labels = ["Current page (visible text)",
                                     "Current page (HTML)",
                                     "Screenshot of the page",
                                     "A variable"]
            saved_source = str(action_item.get("param") or "page").strip() or "page"
            self.ex_source_row = Adw.ComboRow(title="Read from")
            self.ex_source_row.set_model(Gtk.StringList.new(self.ex_source_labels))
            if saved_source in self.ex_sources:
                self.ex_source_row.set_selected(self.ex_sources.index(saved_source))
            else:
                self.ex_source_row.set_selected(0)
            content_group.add(self.ex_source_row)

            self.ex_content_var = str(action_item.get("selector") or "").strip().lstrip("@")
            var_row = Adw.ActionRow(title="Content variable")
            var_row.set_subtitle("The variable the content is read from")
            var_row.set_use_markup(False)
            self.ex_var_btn = Gtk.Button(
                label=f"@{self.ex_content_var}" if self.ex_content_var else "Select variable…")
            self.ex_var_btn.set_valign(Gtk.Align.CENTER)
            self.ex_var_btn.add_css_class("flat")
            self.ex_var_btn.set_tooltip_text("Pick the variable that holds the content")
            self.ex_var_btn.connect("clicked", lambda b: self._pick_content_variable())
            var_row.add_suffix(self.ex_var_btn)
            content_group.add(var_row)

            def on_source_changed(row, *_args):
                source = self.ex_sources[row.get_selected()] if 0 <= row.get_selected() < len(self.ex_sources) else "page"
                var_row.set_sensitive(source == "variable")

            self.ex_source_row.connect("notify::selected", on_source_changed)
            on_source_changed(self.ex_source_row)

            content_box.append(content_group)

            # -- fields --------------------------------------------------------- #
            fields_group = Adw.PreferencesGroup()
            fields_group.set_title("Fields")
            fields_group.set_description(
                "One field per line. Add a description after a colon to tell the "
                "model what to look for.")

            self.ex_fields_entry = Gtk.TextView()
            self.ex_fields_entry.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            self.ex_fields_entry.set_top_margin(8)
            self.ex_fields_entry.set_bottom_margin(8)
            self.ex_fields_entry.set_left_margin(8)
            self.ex_fields_entry.set_right_margin(8)
            self.ex_fields_entry.get_buffer().set_text(
                format_field_lines(action_item.get("fields") or []))

            fields_scrolled = Gtk.ScrolledWindow()
            fields_scrolled.set_child(self.ex_fields_entry)
            fields_scrolled.set_size_request(-1, 140)
            fields_scrolled.add_css_class("code-editor-frame")

            # The example sits behind the text and steps aside as soon as
            # the user writes something.
            self.ex_fields_hint = Gtk.Label(
                label="title: the product title\n"
                      "price: the price with its currency\n"
                      "availability: whether it is in stock")
            self.ex_fields_hint.set_halign(Gtk.Align.START)
            self.ex_fields_hint.set_valign(Gtk.Align.START)
            self.ex_fields_hint.set_margin_start(14)
            self.ex_fields_hint.set_margin_top(14)
            self.ex_fields_hint.set_can_focus(False)
            self.ex_fields_hint.set_selectable(False)
            self.ex_fields_hint.add_css_class("dim-label")
            self.ex_fields_hint.add_css_class("monospace")

            fields_overlay = Gtk.Overlay()
            fields_overlay.set_child(fields_scrolled)
            fields_overlay.add_overlay(self.ex_fields_hint)

            self.ex_fields_row = Adw.ExpanderRow(title="Field list")
            self.ex_fields_row.set_expanded(True)
            self.ex_fields_row.set_child(fields_overlay)
            fields_group.add(self.ex_fields_row)

            def on_fields_changed(buf):
                names = [field["name"] for field in parse_field_lines(self._ex_fields_text())]
                if names:
                    self.ex_fields_row.set_subtitle(
                        f"{len(names)} field(s): {', '.join(names)}")
                else:
                    self.ex_fields_row.set_subtitle("No fields yet")
                self.ex_fields_hint.set_visible(buf.get_char_count() == 0)

            fields_buf = self.ex_fields_entry.get_buffer()
            fields_buf.connect("changed", on_fields_changed)
            on_fields_changed(fields_buf)

            content_box.append(fields_group)

            # -- attachments --------------------------------------------------- #
            self.ai_content_box = content_box
            self.ai_attachments = []
            for attached in (action_item.get("files") or []):
                clean = str(attached).lstrip("@")
                if clean:
                    self.ai_attachments.append(clean)
            self._rebuild_attachment_rows()

            # -- output -------------------------------------------------------- #
            out_group = Adw.PreferencesGroup()
            out_group.set_title("Output")
            out_group.set_description("The dictionary the fields are written to.")

            out_row = Adw.ActionRow(title="Save the fields into")
            out_row.set_use_markup(False)

            clean_attr = str(action_item.get("attr") or "").strip().lstrip("@")
            var_btn = Gtk.Button(label=f"@{clean_attr}" if clean_attr else "Select variable…")
            var_btn.set_valign(Gtk.Align.CENTER)
            var_btn.add_css_class("flat")
            var_btn.set_tooltip_text("Pick the dictionary the fields are written to")
            var_btn.connect("clicked", lambda b: self.open_variable_selector("attr", (dict,)))
            out_row.add_suffix(var_btn)
            out_group.add(out_row)

            content_box.append(out_group)

            self.variable_buttons["attr"] = (var_btn, clean_attr or None, (dict,))

        elif name == "Get List Item by Index":
            add_variable_button("param", "List Variable Name (list):", allowed_types=(list,), current_val="" if is_new else action_item.get("param", ""))
            add_entry("selector", "Index (Integer or @variable):", action_item.get("selector", ""), (int, str))
            add_variable_button("attr", "Save Item into Variable Name:", allowed_types=None, current_val="" if is_new else action_item.get("attr", ""))

        elif name == "Get Folder Item by Index":
            add_variable_button("param", "Folder Variable Name (folder):", allowed_types=(str,), current_val="" if is_new else action_item.get("param", ""))
            
            lbl_sort = Gtk.Label(label="Sort Folder Contents By:")
            lbl_sort.set_halign(Gtk.Align.START)
            content_box.append(lbl_sort)
            
            self.folder_sort_list = ["Name", "Size", "Modification Time"]
            self.folder_sort_dropdown = Gtk.DropDown.new(Gtk.StringList.new(self.folder_sort_list), None)
            curr_sort = action_item.get("by", "Name")
            try:
                self.folder_sort_dropdown.set_selected(self.folder_sort_list.index(curr_sort))
            except ValueError:
                self.folder_sort_dropdown.set_selected(0)
            content_box.append(self.folder_sort_dropdown)

            lbl_order = Gtk.Label(label="Sorting Order:")
            lbl_order.set_halign(Gtk.Align.START)
            content_box.append(lbl_order)

            self.folder_order_list = ["Ascending (Not Reversed)", "Descending (Reversed)"]
            self.folder_order_dropdown = Gtk.DropDown.new(Gtk.StringList.new(self.folder_order_list), None)
            curr_order = action_item.get("extra", "Ascending (Not Reversed)")
            try:
                self.folder_order_dropdown.set_selected(self.folder_order_list.index(curr_order))
            except ValueError:
                self.folder_order_dropdown.set_selected(0)
            content_box.append(self.folder_order_dropdown)

            add_entry("selector", "Index (Integer or @variable):", action_item.get("selector", ""), (int, str))
            add_variable_button("attr", "Save Item into Variable Name:", allowed_types=None, current_val="" if is_new else action_item.get("attr", ""))

        elif name == "Get Dictionary Item":
            add_variable_button("param", "Dictionary Variable Name (dict):", allowed_types=(dict,), current_val="" if is_new else action_item.get("param", ""))
            add_entry("selector", "Key (String or @variable):", action_item.get("selector", ""), str)
            add_variable_button("attr", "Save Value into Variable Name:", allowed_types=None, current_val="" if is_new else action_item.get("attr", ""))

        elif name == "Update List Item by Index":
            add_variable_button("param", "List Variable Name (list):", allowed_types=(list,), current_val="" if is_new else action_item.get("param", ""))
            add_entry("selector", "Index (Integer or @variable):", action_item.get("selector", ""), (int, str))
            add_entry("extra", "New Value (or @variable):", action_item.get("extra", ""), (str, int, float, bool))

        elif name == "Update Dictionary Item":
            add_variable_button("param", "Dictionary Variable Name (dict):", allowed_types=(dict,), current_val="" if is_new else action_item.get("param", ""))
            add_entry("selector", "Key (String or @variable):", action_item.get("selector", ""), str)
            add_entry("extra", "New Value (or @variable):", action_item.get("extra", ""), (str, int, float, bool, dict, list))

        elif name == "Save Dictionary as JSON":
            add_variable_button("param", "Dictionary Variable Name (dict):", allowed_types=(dict,), current_val="" if is_new else action_item.get("param", ""))
            add_entry("extra", "Destination File Path (e.g. data.json):", action_item.get("extra", ""), str)

        elif name == "Delete Variable":
            add_variable_button("param", "Variable Name to Delete:", allowed_types=None, current_val="" if is_new else action_item.get("param", ""))

        elif name == "Math Operation":
            lbl_op = Gtk.Label(label="Operation Type:")
            lbl_op.set_halign(Gtk.Align.START)
            content_box.append(lbl_op)

            self.math_ops = ["Addition (+)", "Subtraction (-)", "Multiplication (*)"]
            self.math_dropdown = Gtk.DropDown.new(Gtk.StringList.new(self.math_ops), None)
            
            curr_param = action_item.get("param", "")
            op_map = {"+": 0, "-": 1, "*": 2}
            matched_op = 0
            for symbol, idx in op_map.items():
                if f" {symbol} " in curr_param:
                    matched_op = idx
                    break
            self.math_dropdown.set_selected(matched_op)
            content_box.append(self.math_dropdown)

            parts = [p.strip() for p in curr_param.split("=", 1)]
            target_var = parts[0] if len(parts) > 1 else ""
            expr_parts = []
            if len(parts) > 1:
                for op in ["+", "-", "*"]:
                    if f" {op} " in parts[1]:
                        expr_parts = [x.strip() for x in parts[1].split(op, 1)]
                        break
            
            val1 = expr_parts[0] if expr_parts else ""
            val2 = expr_parts[1] if len(expr_parts) > 1 else ""

            add_variable_button("target_var", "Save into Variable Name (int, float):", allowed_types=(int, float), current_val="" if is_new else target_var)
            add_entry("val1", "First Value / @variable:", val1, (int, float, str))
            add_entry("val2", "Second Value / @variable:", val2, (int, float, str))

        elif name in ["If Condition", "While Loop"]:
            curr_param = action_item.get("param", "")
            parts = []
            for op in ["==", "!=", ">=", "<=", ">", "<"]:
                if op in curr_param:
                    parts = [p.strip() for p in curr_param.split(op, 1)]
                    break

            curr_var = parts[0] if parts else ""
            add_variable_button("cond_var", "Select Variable to Evaluate:", allowed_types=None, current_val="" if is_new else curr_var)

            lbl_op = Gtk.Label(label="Comparison Operator:")
            lbl_op.set_halign(Gtk.Align.START)
            content_box.append(lbl_op)

            self.ops_list = ["Equal to (==)", "Not Equal to (!=)", "Bigger than (>)", "Smaller than (<)", "Bigger or Equal (>=)", "Smaller or Equal (<=)"]
            self.op_symbols = ["==", "!=", ">", "<", ">=", "<="]
            self.op_dropdown = Gtk.DropDown.new(Gtk.StringList.new(self.ops_list), None)
            
            matched_op_idx = 0
            for i, symbol in enumerate(self.op_symbols):
                if f" {symbol} " in curr_param or curr_param.startswith(symbol):
                    matched_op_idx = i
                    break
            self.op_dropdown.set_selected(matched_op_idx)
            content_box.append(self.op_dropdown)

            curr_val = parts[1] if len(parts) > 1 else ""
            curr_val = curr_val.strip("'\"")

            _, selected_var_name, _ = self.variable_buttons["cond_var"]
            var_val_obj = parent.variables.get(selected_var_name, "") if selected_var_name else ""
            expected_var_type = type(var_val_obj) if var_val_obj is not None else str

            add_entry("compare_val", "Value to Compare Against (or @variable):", curr_val, expected_var_type)

        elif name == "Try / Catch":
            add_variable_button("attr", "Save Error Message into Variable Name (string):", allowed_types=(str,), current_val="" if is_new else action_item.get("attr", ""))

        elif name == "Repeat Loop":
            add_entry("param", "Number of Repetitions (Count or @variable):", action_item.get("param", ""), int)

        elif name == "Drag and Drop Element":
            lbl_src = Gtk.Label(label="Source Element Selector (Drag From):")
            lbl_src.set_halign(Gtk.Align.START)
            content_box.append(lbl_src)

            self.src_strategies = ["XPath", "CSS Selector", "ID", "Class Name", "Name", "Tag Name"]
            self.src_by_dropdown = Gtk.DropDown.new(Gtk.StringList.new(self.src_strategies), None)
            try:
                curr_src_by = action_item.get("src_by", parent.webdriver_config.get("default_selector", "XPath"))
                self.src_by_dropdown.set_selected(self.src_strategies.index(curr_src_by))
            except ValueError:
                self.src_by_dropdown.set_selected(0)
            content_box.append(self.src_by_dropdown)

            add_entry("src_selector", "Source Locator Value (or @variable):", action_item.get("src_selector", ""), str)

            lbl_tgt = Gtk.Label(label="Target Element Selector (Drop Onto):")
            lbl_tgt.set_halign(Gtk.Align.START)
            content_box.append(lbl_tgt)

            self.tgt_strategies = ["XPath", "CSS Selector", "ID", "Class Name", "Name", "Tag Name"]
            self.tgt_by_dropdown = Gtk.DropDown.new(Gtk.StringList.new(self.tgt_strategies), None)
            try:
                curr_tgt_by = action_item.get("tgt_by", parent.webdriver_config.get("default_selector", "XPath"))
                self.tgt_by_dropdown.set_selected(self.tgt_strategies.index(curr_tgt_by))
            except ValueError:
                self.tgt_by_dropdown.set_selected(0)
            content_box.append(self.tgt_by_dropdown)

            add_entry("tgt_selector", "Target Locator Value (or @variable):", action_item.get("tgt_selector", ""), str)

        elif name in single_element_actions:
            lbl_by = Gtk.Label(label="Element Selection Method (By):")
            lbl_by.set_halign(Gtk.Align.START)
            content_box.append(lbl_by)

            self.strategies = ["XPath", "CSS Selector", "ID", "Class Name", "Name", "Tag Name", "Link Text", "Partial Link Text"]
            self.by_dropdown = Gtk.DropDown.new(Gtk.StringList.new(self.strategies), None)
            
            curr_by = action_item.get("by", parent.webdriver_config.get("default_selector", "XPath"))
            try:
                self.by_dropdown.set_selected(self.strategies.index(curr_by))
            except ValueError:
                self.by_dropdown.set_selected(0)
            content_box.append(self.by_dropdown)

            add_entry("selector", "Locator Value (or @variable):", action_item.get("selector", ""), str)

            if name == "Type Text":
                add_entry("extra", "Text to type (or @variable):", action_item.get("extra", ""), str)
            elif name == "Press Key":
                add_entry("extra", "Special Key or @variable:", action_item.get("extra", ""), str)
            elif name == "Select Dropdown Option":
                add_entry("extra", "Option text/value or @variable:", action_item.get("extra", ""), str)
            elif name == "Upload File":
                add_variable_button("extra", "File Variable:", allowed_types=(str,), current_val="" if is_new else action_item.get("extra", ""))
            elif name == "Get Element Text":
                add_variable_button("extra", "Save into variable name (string):", allowed_types=(str,), current_val="" if is_new else action_item.get("extra", ""))
            elif name == "Get Element Attribute":
                add_entry("attr", "Attribute name (e.g. href, src):", action_item.get("attr", ""), str)
                add_variable_button("extra", "Save into variable name (string):", allowed_types=(str,), current_val="" if is_new else action_item.get("extra", ""))
            elif name == "Save Element to Disk":
                add_entry("attr", "Source Attribute to Download (e.g. src, href):", action_item.get("attr", ""), str)
                add_variable_button("extra", "Destination Folder Variable:", allowed_types=(str,), current_val="" if is_new else action_item.get("extra", ""))
            elif name == "Extract Table Data":
                add_variable_button("extra", "Save table rows into variable name (list):", allowed_types=(list,), current_val="" if is_new else action_item.get("extra", ""))

        elif name in ("Get Page Title", "Get Current URL"):
            add_variable_button("extra", "Save into variable name (string):", allowed_types=(str,), current_val="" if is_new else action_item.get("extra", ""))

        else:
            param_labels = {
                "Open URL": ("Target URL (or @variable):", str),
                "Scroll by Pixels": ("Scroll Amount X, Y (or @variable):", str),
                "Set Window Size": ("Window Width, Height (or @variable):", str),
                "Wait for Page to Load": ("Timeout seconds (or @variable):", (int, float)),
                "Wait for URL to Contain": ("Expected URL substring (or @variable):", str),
                "Wait for Page Title": ("Expected Page Title (or @variable):", str),
                "Set Variable": ("Assignment (e.g. status = active):", (str, int, float, bool)),
                "Wait": ("Duration seconds (or @variable):", (int, float)),
                "Switch Tab": ("Target Tab Index (or @variable):", int),
                "Switch to Frame": ("Frame Name/ID/Index (or @variable):", (str, int)),
                "Add Cookie": ("Cookie Name=Value (or @variable):", str),
                "Delete Cookie": ("Cookie Name (or @variable):", str),
                "Take Screenshot": ("Destination File Path (or @variable):", str)
            }

            if name in param_labels:
                lbl_text, expected_t = param_labels[name]
                add_entry("param", lbl_text, action_item.get("param", ""), expected_t)
            else:
                lbl = Gtk.Label(label="No configuration needed for this action.")
                lbl.set_halign(Gtk.Align.START)
                content_box.append(lbl)

        save_btn = Gtk.Button(label="Add Action" if is_new else "Save Changes")
        save_btn.add_css_class("suggested-action")
        save_btn.add_css_class("pill")
        save_btn.set_margin_top(12)
        save_btn.connect("clicked", self.on_save_clicked)
        content_box.append(save_btn)

    def open_variable_selector(self, key, allowed_types):
        def on_selected(var_name):
            btn, _, _ = self.variable_buttons[key]
            clean_name = var_name.lstrip("@")
            btn.set_label(f"@{clean_name}")
            self.variable_buttons[key] = (btn, clean_name, allowed_types)

        def on_created(var_name, var_val):
            pass

        popup = VariableSelectorPopup(parent_edit_dialog=self, allowed_types=allowed_types, on_variable_selected=on_selected, on_variable_created=on_created)
        popup.present()

    # -- Prompt AI ----------------------------------------------------------- #
    def _refresh_ai_models(self, selected=""):
        """Fill the model dropdown from the models the AI settings know about.

        The provider and the model are chosen once in *AI Settings*; the
        action only mirrors them, so the list comes from there.
        """
        row = getattr(self, "ai_model_row", None)
        if row is None:
            return
        cfg = getattr(self.parent_window, "ai_config", None) or {}
        models = []
        for name in (cfg.get("available_models") or []):
            if str(name) not in models:
                models.append(str(name))
        current = str(selected or cfg.get("model") or "")
        if current and current not in models:
            models.insert(0, current)

        self.ai_model_names = models if models else [NO_MODEL_LABEL]
        row.set_model(Gtk.StringList.new(self.ai_model_names))
        try:
            row.set_selected(self.ai_model_names.index(current))
        except ValueError:
            row.set_selected(0)

    # -- Extract Fields with AI ----------------------------------------------- #
    def _ex_fields_text(self):
        """The field list the user wrote, as text."""
        buf = self.ex_fields_entry.get_buffer()
        return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)

    def _pick_content_variable(self):
        """Pick the variable the content is read from.

        This one is not registered in ``variable_buttons``: it is only read
        when the source is a variable, so it may be empty for the other
        sources.
        """
        def on_selected(var_name):
            clean = str(var_name).lstrip("@")
            self.ex_content_var = clean
            self.ex_var_btn.set_label(f"@{clean}")

        popup = VariableSelectorPopup(
            parent_edit_dialog=self, allowed_types=(str, list),
            on_variable_selected=on_selected,
            on_variable_created=lambda name, value: None)
        popup.present()

    def _rebuild_attachment_rows(self):
        """Rebuild the group that lists the attached file variables.

        An Adw group cannot take a row back out, so the whole group is
        replaced and put back where it was.
        """
        old = getattr(self, "ai_attach_group", None)
        parent = old.get_parent() if old is not None else None
        previous = old.get_prev_sibling() if old is not None else None

        group = Adw.PreferencesGroup()
        group.set_title("Attachments")
        group.set_description(
            "Files that are sent to the model together with the prompt.")

        attachments = getattr(self, "ai_attachments", [])
        if not attachments:
            empty_row = Adw.ActionRow(title="No files attached")
            empty_row.set_subtitle("Use the button next to the title to attach one.")
            group.add(empty_row)

        for name in attachments:
            row = Adw.ActionRow(title=f"@{name}")
            row.set_use_markup(False)
            remove_btn = Gtk.Button(icon_name="user-trash-symbolic")
            remove_btn.add_css_class("flat")
            remove_btn.set_valign(Gtk.Align.CENTER)
            remove_btn.set_tooltip_text("Remove this attachment")
            remove_btn.connect("clicked", lambda b, n=name: self.on_remove_attachment(n))
            row.add_suffix(remove_btn)
            group.add(row)

        attach_btn = Gtk.Button(label="Attach…")
        attach_btn.set_valign(Gtk.Align.CENTER)
        attach_btn.add_css_class("flat")
        attach_btn.set_tooltip_text("Attach a variable holding a file")
        attach_btn.connect("clicked", self.on_attach_file_variable)
        group.set_header_suffix(attach_btn)

        if parent is not None:
            parent.remove(old)
            if previous is not None:
                parent.insert_child_after(group, previous)
            else:
                parent.append(group)
                parent.reorder_child(group, 0)
        else:
            box = getattr(self, "ai_content_box", None)
            if box is not None:
                box.append(group)
        self.ai_attach_group = group

    def on_remove_attachment(self, name):
        if name in getattr(self, "ai_attachments", []):
            self.ai_attachments.remove(name)
        self._rebuild_attachment_rows()

    def on_attach_file_variable(self, button):
        """Attach a variable holding a file (or a list of files) to the prompt."""
        def on_selected(var_name):
            clean = str(var_name).lstrip("@")
            if clean and clean not in getattr(self, "ai_attachments", []):
                self.ai_attachments.append(clean)
            self._rebuild_attachment_rows()

        def on_created(var_name, var_val):
            on_selected(var_name)

        popup = VariableSelectorPopup(
            parent_edit_dialog=self,
            allowed_types=(str, list),
            on_variable_selected=on_selected,
            on_variable_created=on_created,
        )
        popup.present()

    def on_open_ai_settings(self, button):
        """Show *AI Settings* without throwing this dialog's work away.

        The action editor is modal, so a settings window shown on top of it
        would sit behind the grab and could not be used.  The editor is hidden
        for the visit and brought back when the settings window closes.
        """
        parent = self.parent_window
        if parent is None or not hasattr(parent, "open_settings_window"):
            return
        self.hide()
        try:
            window = parent.open_settings_window("ai_settings")
        except Exception:
            self.show()
            return

        def on_settings_closed(*_args):
            def restore():
                self._refresh_ai_models()
                self.show()
                return False
            GLib.idle_add(restore)
            return False

        window.connect("close-request", on_settings_closed)

    def on_save_clicked(self, button):
        for key, (btn, vname, allowed_types) in self.variable_buttons.items():
            if not vname:
                self.show_error(f"Please select a variable for field '{key}'.")
                return
            
            base_vname, path_keys = split_var_path(vname)
            if allowed_types and base_vname in self.parent_window.variables:
                val = self.parent_window.variables[base_vname]
                if path_keys:
                    try:
                        resolved_val = walk_path(val, path_keys)
                    except (KeyError, IndexError, TypeError):
                        resolved_val = None  # sub-item not resolvable here; skip the type check
                    if resolved_val is not None and not isinstance(resolved_val, allowed_types):
                        type_names = " / ".join(t.__name__ for t in allowed_types)
                        self.show_error(f"Sub-item '@{vname}' has incompatible type, requires: {type_names}.")
                        return
                else:
                    if not isinstance(val, allowed_types):
                        type_names = " / ".join(t.__name__ for t in allowed_types)
                        self.show_error(f"Variable '@{vname}' has type '{type(val).__name__}', but this field requires type(s): {type_names}.")
                        return

        for key, (entry, expected_type) in self.entries.items():
            val_text = entry.get_text().strip()
            if not val_text:
                self.show_error(f"Field '{key}' cannot be empty.")
                return
            if val_text.startswith("@"):
                vname = val_text[1:].split("[")[0]
                if vname in self.parent_window.variables:
                    continue
                else:
                    self.show_error(f"Variable '{val_text}' not found in defined variables.")
                    return

            if val_text and not val_text.startswith("@"):
                try:
                    if expected_type == int:
                        int(val_text)
                    elif expected_type == float:
                        float(val_text)
                    elif expected_type == (int, float):
                        float(val_text)
                    elif expected_type == bool:
                        if val_text.lower() not in ["true", "false"]:
                            raise ValueError("Must be True or False")
                except Exception as e:
                    type_desc = " / ".join(t.__name__ for t in expected_type) if isinstance(expected_type, tuple) else expected_type.__name__
                    self.show_error(f"Invalid value for '{key}': expected {type_desc}. Error: {e}")
                    return

        if self.action_item["name"] == "Comment / Note":
            buf = self.comment_entry.get_buffer()
            self.action_item["param"] = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)

        elif self.action_item["name"] == "Run Python Code":
            buf = self.python_entry.get_buffer()
            self.action_item["param"] = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)

        elif self.action_item["name"] == "Execute JavaScript":
            buf = self.js_entry.get_buffer()
            self.action_item["param"] = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)

        elif self.action_item["name"] == "Run Shell Command / Script":
            buf = self.shell_entry.get_buffer()
            self.action_item["param"] = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
            if "attr" in self.variable_buttons:
                _, vname, _ = self.variable_buttons["attr"]
                self.action_item["attr"] = vname

        elif self.action_item["name"] == "RegEx Match / Extract":
            for k in ["param", "selector", "extra"]:
                if k in self.entries:
                    self.action_item[k] = self.entries[k][0].get_text()
            if "attr" in self.variable_buttons:
                _, vname, _ = self.variable_buttons["attr"]
                self.action_item["attr"] = vname

        elif self.action_item["name"] in ["User Prompt / Ask for User Input", "Try / Catch"]:
            if "param" in self.entries:
                self.action_item["param"] = self.entries["param"][0].get_text()
            if "attr" in self.variable_buttons:
                _, vname, _ = self.variable_buttons["attr"]
                self.action_item["attr"] = vname

        elif self.action_item["name"] == "API Call":
            self.action_item["by"] = self.methods_list[self.method_dropdown.get_selected()]
            if "param" in self.entries:
                self.action_item["param"] = self.entries["param"][0].get_text()
            if "extra" in self.entries:
                self.action_item["extra"] = self.entries["extra"][0].get_text()
            if "selector" in self.entries:
                self.action_item["selector"] = self.entries["selector"][0].get_text()
            if "attr" in self.variable_buttons:
                _, vname, _ = self.variable_buttons["attr"]
                self.action_item["attr"] = vname

        elif self.action_item["name"] == "Prompt AI":
            buf = self.ai_prompt_entry.get_buffer()
            prompt_text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
            if not prompt_text.strip():
                self.show_error("The prompt cannot be empty.")
                return
            self.action_item["param"] = prompt_text

            providers = getattr(self, "ai_providers", [])
            idx = self.ai_provider_row.get_selected()
            if 0 <= idx < len(providers):
                self.action_item["by"] = providers[idx]

            names = getattr(self, "ai_model_names", [])
            idx = self.ai_model_row.get_selected()
            if 0 <= idx < len(names) and names[idx] != NO_MODEL_LABEL:
                self.action_item["extra"] = names[idx]

            self.action_item["files"] = list(getattr(self, "ai_attachments", []))

            if "attr" in self.variable_buttons:
                _, vname, _ = self.variable_buttons["attr"]
                self.action_item["attr"] = vname

        elif self.action_item["name"] == "Extract Fields with AI":
            from webstudio.ai import parse_field_lines

            fields = parse_field_lines(self._ex_fields_text())
            if not fields:
                self.show_error("Add at least one field to extract.")
                return
            self.action_item["fields"] = fields

            idx = self.ex_source_row.get_selected()
            if 0 <= idx < len(self.ex_sources):
                self.action_item["param"] = self.ex_sources[idx]

            if self.ex_sources[self.ex_source_row.get_selected()] == "variable":
                if not self.ex_content_var:
                    self.show_error("Select the variable the content is read from.")
                    return
                self.action_item["selector"] = self.ex_content_var
            else:
                self.action_item["selector"] = ""

            providers = getattr(self, "ai_providers", [])
            idx = self.ai_provider_row.get_selected()
            if 0 <= idx < len(providers):
                self.action_item["by"] = providers[idx]

            names = getattr(self, "ai_model_names", [])
            idx = self.ai_model_row.get_selected()
            if 0 <= idx < len(names) and names[idx] != NO_MODEL_LABEL:
                self.action_item["extra"] = names[idx]

            self.action_item["files"] = list(getattr(self, "ai_attachments", []))

            if "attr" in self.variable_buttons:
                _, vname, _ = self.variable_buttons["attr"]
                self.action_item["attr"] = vname

        elif self.action_item["name"] in ["Get List Item by Index", "Get Dictionary Item", "Get Folder Item by Index", "Update List Item by Index", "Update Dictionary Item", "Save Dictionary as JSON", "Delete Variable"]:
            if "param" in self.variable_buttons:
                _, vname, _ = self.variable_buttons["param"]
                self.action_item["param"] = f"@{vname.lstrip('@')}" if vname else ""
            if hasattr(self, "folder_sort_dropdown"):
                self.action_item["by"] = self.folder_sort_list[self.folder_sort_dropdown.get_selected()]
            if hasattr(self, "folder_order_dropdown"):
                self.action_item["extra"] = self.folder_order_list[self.folder_order_dropdown.get_selected()]
            for k in ["selector", "extra"]:
                if k in self.entries:
                    self.action_item[k] = self.entries[k][0].get_text()
            if "attr" in self.variable_buttons:
                _, vname, _ = self.variable_buttons["attr"]
                self.action_item["attr"] = vname

        elif self.action_item["name"] == "Upload File":
            if "extra" in self.variable_buttons:
                _, vname, _ = self.variable_buttons["extra"]
                self.action_item["extra"] = f"@{vname.lstrip('@')}" if vname else ""

        elif self.action_item["name"] == "Save Element to Disk":
            if "attr" in self.entries:
                self.action_item["attr"] = self.entries["attr"][0].get_text()
            if "extra" in self.variable_buttons:
                _, vname, _ = self.variable_buttons["extra"]
                self.action_item["extra"] = f"@{vname.lstrip('@')}" if vname else ""

        elif self.action_item["name"] == "Math Operation":
            op_idx = self.math_dropdown.get_selected()
            symbol_map = {0: "+", 1: "-", 2: "*"}
            op_symbol = symbol_map.get(op_idx, "+")
            
            _, tvar, _ = self.variable_buttons["target_var"]
            v1 = self.entries["val1"][0].get_text().strip() or "0"
            v2 = self.entries["val2"][0].get_text().strip() or "0"
            self.action_item["param"] = f"{tvar.lstrip('@')} = {v1} {op_symbol} {v2}"

        elif self.action_item["name"] in ["If Condition", "While Loop"]:
            _, selected_var, _ = self.variable_buttons["cond_var"]
            op_idx = self.op_dropdown.get_selected()
            selected_op = self.op_symbols[op_idx]
            
            compare_to = self.entries["compare_val"][0].get_text().strip()
            
            clean_var = selected_var.lstrip("@")
            var_expr = f"@{clean_var}"
            
            if compare_to.startswith("@"):
                self.action_item["param"] = f"{var_expr} {selected_op} {compare_to}"
            else:
                is_numeric = False
                try:
                    float(compare_to)
                    is_numeric = True
                except ValueError:
                    pass

                is_bool_or_none = compare_to.lower() in ["true", "false", "none"]

                if is_numeric or is_bool_or_none:
                    self.action_item["param"] = f"{var_expr} {selected_op} {compare_to}"
                else:
                    self.action_item["param"] = f"{var_expr} {selected_op} '{compare_to}'"

        elif self.action_item["name"] == "Repeat Loop":
            self.action_item["param"] = self.entries["param"][0].get_text()

        elif self.action_item["name"] == "Drag and Drop Element":
            self.action_item["src_by"] = self.src_strategies[self.src_by_dropdown.get_selected()]
            self.action_item["src_selector"] = self.entries["src_selector"][0].get_text().strip()
            self.action_item["tgt_by"] = self.tgt_strategies[self.tgt_by_dropdown.get_selected()]
            self.action_item["tgt_selector"] = self.entries["tgt_selector"][0].get_text().strip()

        if hasattr(self, "by_dropdown"):
            self.action_item["by"] = self.strategies[self.by_dropdown.get_selected()]
        
        for k in ["selector", "extra", "attr", "param"]:
            if k in self.entries and self.action_item["name"] not in ["Math Operation", "API Call", "Comment / Note", "Run Python Code", "Execute JavaScript", "Run Shell Command / Script", "RegEx Match / Extract", "User Prompt / Ask for User Input", "Get List Item by Index", "Get Dictionary Item", "Get Folder Item by Index", "Update List Item by Index", "Update Dictionary Item", "Save Dictionary as JSON", "Delete Variable", "Try / Catch", "Upload File", "Save Element to Disk", "Prompt AI"]:
                self.action_item[k] = self.entries[k][0].get_text()

        if "extra" in self.variable_buttons and self.action_item["name"] in ["Get Element Text", "Get Element Attribute", "Extract Table Data", "Get Page Title", "Get Current URL"]:
            _, vname, _ = self.variable_buttons["extra"]
            self.action_item["extra"] = vname

        self.on_saved(self.action_item, self.is_new)
        self.close()

    def show_error(self, message):
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Validation Error",
            body=message
        )
        dialog.add_response("ok", "OK")
        dialog.present()


class AddActionDialog(Adw.Window):
    def __init__(self, parent, on_action_selected):
        super().__init__(transient_for=parent, modal=True)
        self.on_action_selected = on_action_selected
        self.parent_window = parent

        self.set_default_size(520, 650)
        self.set_title("Select Action to Add")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        content_box.set_margin_top(16)
        content_box.set_margin_bottom(20)
        content_box.set_margin_start(20)
        content_box.set_margin_end(20)

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Search actions...")
        self.search_entry.connect("search-changed", self.on_search_changed)
        content_box.append(self.search_entry)

        from webstudio.actions.catalog import ACTION_CATALOG
        self.catalog = ACTION_CATALOG

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        
        self.list_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.populate_catalog_list("")

        scrolled.set_child(self.list_container)
        content_box.append(scrolled)
        toolbar_view.set_content(content_box)

    def populate_catalog_list(self, filter_text):
        while child := self.list_container.get_first_child():
            self.list_container.remove(child)

        filter_lower = filter_text.lower().strip()

        for category_name, actions in self.catalog.items():
            filtered_actions = []
            for action_name, action_desc in actions:
                if not filter_lower or filter_lower in action_name.lower() or filter_lower in action_desc.lower():
                    filtered_actions.append((action_name, action_desc))

            if not filtered_actions:
                continue

            cat_label = Gtk.Label(label=category_name)
            cat_label.add_css_class("heading")
            cat_label.set_halign(Gtk.Align.START)
            self.list_container.append(cat_label)

            list_box = Gtk.ListBox()
            list_box.add_css_class("boxed-list")
            
            for action_name, action_desc in filtered_actions:
                row = _plain_row(title=action_name, subtitle=action_desc)
                row.set_activatable(True)
                row.connect("activated", lambda r, name=action_name: self.on_action_chosen(name))
                list_box.append(row)
            
            self.list_container.append(list_box)

    def on_search_changed(self, entry):
        text = entry.get_text()
        self.populate_catalog_list(text)

    def on_action_chosen(self, action_name):
        self.close()

        has_children = action_name in ["If Condition", "Else Block", "Repeat Loop", "While Loop", "Try / Catch", "Catch Block", "Finally Block"]
        default_by = self.parent_window.webdriver_config.get("default_selector", "XPath")

        action_obj = {
            "name": action_name,
            "by": "GET" if action_name == "API Call" else default_by,
            "selector": "",
            "src_by": default_by,
            "src_selector": "",
            "tgt_by": default_by,
            "tgt_selector": "",
            "extra": "",
            "attr": "src",
            "param": "",
            "children": [] if has_children else None,
            "collapsed": False
        }

        if action_name == "Prompt AI":
            # Start from the provider, model and answer variable the AI
            # settings already hold, so the action is usable right away.
            ai_cfg = getattr(self.parent_window, "ai_config", None) or {}
            action_obj["by"] = str(ai_cfg.get("provider") or "ollama")
            action_obj["extra"] = str(ai_cfg.get("model") or "")
            action_obj["attr"] = "ai_response"
            action_obj["files"] = []

        if action_name == "Extract Fields with AI":
            # The same defaults, plus the content source and an empty field
            # list the user fills in.
            ai_cfg = getattr(self.parent_window, "ai_config", None) or {}
            action_obj["by"] = str(ai_cfg.get("provider") or "ollama")
            action_obj["extra"] = str(ai_cfg.get("model") or "")
            action_obj["attr"] = "ai_fields"
            action_obj["param"] = "page"
            action_obj["selector"] = ""
            action_obj["files"] = []
            action_obj["fields"] = []

        edit_dialog = EditActionDialog(parent=self.parent_window, action_item=action_obj, on_saved=self.parent_window.on_new_action_configured, is_new=True)
        edit_dialog.present()
