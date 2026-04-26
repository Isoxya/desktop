# -*- coding: utf-8 -*-
import os
import json
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib  # noqa: E402

from webstudio import commands  # noqa: E402
from webstudio import variables as variable_module  # noqa: E402
from webstudio.actions.catalog import BLOCK_ACTIONS  # noqa: E402
from webstudio.actions.dialog_builder import ActionDialog  # noqa: E402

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


# A row that has no old value yet.  It is not a possible project value, so
# it can safely mark a freshly added list/dictionary row.
_NEW_ROW = object()


def _row_text(value):
    """How a list/dictionary row shows an existing value.

    Containers are shown as JSON so nested lists and dictionaries keep
    their shape instead of becoming Python's repr of a string.
    """
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return "" if value is None else str(value)


def _new_row_value(text):
    """The value of a row that did not exist before.

    New rows follow the familiar text/number/boolean reading.  A JSON list
    or dictionary is accepted too, so a nested container can be entered
    without a second dialog.
    """
    text = str(text or "").strip()
    if text.lower() == "true":
        return True
    if text.lower() == "false":
        return False
    if text.startswith(("{", "[")):
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, (dict, list)):
            return parsed
    try:
        if "." in text or "e" in text.lower():
            return float(text)
        return int(text)
    except ValueError:
        return str(text)


def _row_value(text, original):
    """The value a row now holds, keeping an existing value's kind."""
    if original is _NEW_ROW:
        return _new_row_value(text)
    return variable_module.parse_like(text, original)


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

        toolbar_view.set_content(content_box)
        self.populate_list("")

    def populate_list(self, filter_text):
        while child := self.list_box.get_first_child():
            self.list_box.remove(child)

        main_win = getattr(self.edit_dialog, "parent_window", None)
        variables = (main_win.variables
                     if main_win and hasattr(main_win, "variables") else {})
        filter_lower = filter_text.lower().strip()

        for var_name, var_val in variable_module.walk(variables):
            is_valid_type = (not self.allowed_types
                             or isinstance(var_val, self.allowed_types))
            haystack = f"{var_name} {_short(var_val)}".lower()
            if filter_lower and filter_lower not in haystack:
                continue

            row = _plain_row(
                title=f"@{var_name}",
                subtitle=(f"Type: {type(var_val).__name__} | "
                          f"Value: {_short(var_val)}")
                + ("" if is_valid_type else " (Incompatible Type)"),
            )
            row.set_activatable(is_valid_type)
            if not is_valid_type:
                row.set_sensitive(False)
            else:
                row.connect("activated",
                            lambda r, name=var_name: self.on_chosen(name))
            self.list_box.append(row)

    def on_search_changed(self, entry):
        self.populate_list(entry.get_text())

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
                                    commands.variable_add_command(
                                        var_name,
                                        variable_module.type_from_menu(t_idx),
                                        path, path=var_name)):
                                return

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
                type_name = variable_module.type_from_menu(t_idx)
                if old_name and old_name in main_win.variables:
                    line = commands.variable_edit_command(
                        old_name, val,
                        new_name if new_name != old_name else None)
                else:
                    line = commands.variable_add_command(
                        new_name, type_name, val, path=new_name)
                if not main_win.run_variable_command(line):
                    return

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
        
        type_names = list(variable_module.TYPE_MENU_LABELS)
        type_label = (type_names[var_type_idx]
                      if 0 <= var_type_idx < len(type_names) else "Variable")
        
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
        # A name is written into @references and conditions, where a space
        # would end it, so one is stored as an underscore.
        self.name_entry.set_tooltip_text('Spaces are stored as "_".')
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

        elif var_type_idx == 7:  # Number
            lbl_val = Gtk.Label(label="Number Value:")
            lbl_val.set_halign(Gtk.Align.START)
            content_box.append(lbl_val)
            self.val_entry = Gtk.Entry()
            self.val_entry.set_placeholder_text("(number)")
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
                    self.add_list_row(_row_text(item), original=item)
            elif var_val is not None:
                self.add_list_row(_row_text(var_val), original=var_val)
            if not self.list_row_entries:
                self.add_list_row("", placeholder=True)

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
                    self.add_dict_row(str(k), _row_text(v), original=v)
            if not self.dict_row_entries:
                self.add_dict_row("", "", placeholder=True)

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

    def add_list_row(self, item_str, original=_NEW_ROW, placeholder=False):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        entry = Gtk.Entry()
        entry.set_placeholder_text(
            "Text, number, true/false, or JSON for a list/dictionary")
        entry.set_text(item_str)
        entry.set_hexpand(True)
        entry._original_value = original
        entry._placeholder_row = placeholder

        del_btn = Gtk.Button(icon_name="user-trash-symbolic")
        del_btn.add_css_class("flat")
        del_btn.connect(
            "clicked",
            lambda b, r=row, ent=entry: (
                self.list_rows_container.remove(r),
                self.list_row_entries.remove(ent)))

        row.append(entry)
        row.append(del_btn)
        self.list_rows_container.append(row)
        self.list_row_entries.append(entry)

    def add_dict_row(self, key_str, val_str, original=_NEW_ROW,
                     placeholder=False):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        k_entry = Gtk.Entry()
        k_entry.set_placeholder_text("Key")
        k_entry.set_text(key_str)
        k_entry.set_hexpand(True)

        v_entry = Gtk.Entry()
        v_entry.set_placeholder_text(
            "Text, number, true/false, or JSON for a list/dictionary")
        v_entry.set_text(val_str)
        v_entry.set_hexpand(True)
        v_entry._original_value = original
        v_entry._placeholder_row = placeholder

        del_btn = Gtk.Button(icon_name="user-trash-symbolic")
        del_btn.add_css_class("flat")
        del_btn.connect(
            "clicked",
            lambda b, r=row, entries=(k_entry, v_entry): (
                self.dict_rows_container.remove(r),
                self.dict_row_entries.remove(entries)))

        row.append(k_entry)
        row.append(v_entry)
        row.append(del_btn)

        self.dict_rows_container.append(row)
        self.dict_row_entries.append((k_entry, v_entry))

    def on_save_clicked(self, button):
        name = variable_module.normalize_name(self.name_entry.get_text())
        if name != self.name_entry.get_text():
            # Show what will be stored, so a duplicate check is about the
            # name the project will actually hold.
            self.name_entry.set_text(name)
            self.name_entry.set_position(-1)
        if not name and not self.is_container_item:
            return

        # A name that is kept as it is may be an old one the palette would
        # not make today (a dotted key, say); only a name being made or
        # changed has to follow the rule.
        problem = (variable_module.name_problem(name)
                   if name and name != self.old_name else "")
        if problem:
            dialog = Adw.MessageDialog(
                transient_for=self,
                heading="Invalid Variable Name",
                body=problem,
            )
            dialog.add_response("ok", "OK")
            dialog.present()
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
            elif self.var_type_idx == 7:  # Number
                parsed_val = float(self.val_entry.get_text().strip())
            elif self.var_type_idx == 2:  # Boolean
                parsed_val = (self.bool_dropdown.get_selected() == 0)
            elif self.var_type_idx == 3:  # List
                parsed_val = []
                for entry in self.list_row_entries:
                    txt = entry.get_text()
                    original = getattr(entry, "_original_value", _NEW_ROW)
                    placeholder = getattr(entry, "_placeholder_row", False)
                    if placeholder and not txt.strip():
                        continue
                    # An empty row that already existed is an empty string;
                    # a blank placeholder is only the "add" affordance.
                    parsed_val.append(_row_value(txt, original))
            elif self.var_type_idx == 4:  # Dictionary
                parsed_val = {}
                for k_ent, v_ent in self.dict_row_entries:
                    key = k_ent.get_text().strip()
                    txt = v_ent.get_text()
                    original = getattr(v_ent, "_original_value", _NEW_ROW)
                    placeholder = getattr(v_ent, "_placeholder_row", False)
                    if placeholder and not key and not txt.strip():
                        continue
                    if not key:
                        if txt.strip():
                            raise variable_module.VariableError(
                                "A dictionary item needs a key.")
                        continue
                    if key in parsed_val:
                        raise variable_module.VariableError(
                            f'Dictionary key "{key}" is used more than once.')
                    parsed_val[key] = _row_value(txt, original)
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


class EditActionDialog(ActionDialog):
    """The action editor, built from the schema by :class:`ActionDialog`.

    The form only gathers values; saving writes a command line and hands it
    to the command engine, so this editor and the palette use one path.
    ``on_saved`` is kept for older callers but is no longer needed: the
    command engine performs the change.
    """

    def __init__(self, parent, action_item, on_saved=None, is_new=False,
                 target_list=None):
        super().__init__(
            parent=parent,
            action_item=action_item,
            is_new=is_new,
            target_list=target_list,
        )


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

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        content_box.set_margin_top(24)
        content_box.set_margin_bottom(24)
        content_box.set_margin_start(24)
        content_box.set_margin_end(24)

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Search actions...")
        self.search_entry.connect("search-changed", self.on_search_changed)
        content_box.append(self.search_entry)

        from webstudio.actions.catalog import ACTION_CATALOG
        self.catalog = ACTION_CATALOG

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)

        self.list_container = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.populate_catalog_list("")

        scrolled.set_child(self.list_container)
        content_box.append(scrolled)
        toolbar_view.set_content(content_box)

    def populate_catalog_list(self, filter_text):
        while child := self.list_container.get_first_child():
            self.list_container.remove(child)

        filter_lower = filter_text.lower().strip()
        found = False

        for category_name, actions in self.catalog.items():
            filtered_actions = []
            for action_name, action_desc in actions:
                if not filter_lower or filter_lower in action_name.lower() or filter_lower in action_desc.lower():
                    filtered_actions.append((action_name, action_desc))

            if not filtered_actions:
                continue

            found = True
            group = Adw.PreferencesGroup()
            group.set_title(GLib.markup_escape_text(category_name))

            for action_name, action_desc in filtered_actions:
                row = _plain_row(title=action_name, subtitle=action_desc)
                row.set_activatable(True)
                row.connect("activated", lambda r, name=action_name: self.on_action_chosen(name))
                group.add(row)

            self.list_container.append(group)

        if not found:
            empty = Adw.StatusPage()
            empty.set_icon_name("system-search-symbolic")
            empty.set_title("No Actions Found")
            empty.set_description("Nothing matches your search.")
            empty.set_vexpand(True)
            self.list_container.append(empty)

    def on_search_changed(self, entry):
        text = entry.get_text()
        self.populate_catalog_list(text)

    def on_action_chosen(self, action_name):
        self.close()

        has_children = action_name in BLOCK_ACTIONS
        default_by = self.parent_window.webdriver_config.get("default_selector", "XPath")

        action_obj = {
            "name": action_name,
            "by": "GET" if action_name == "API_Call" else default_by,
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

        if action_name == "Prompt_AI":
            # Start from the provider, model and answer variable the AI
            # settings already hold, so the action is usable right away.
            ai_cfg = getattr(self.parent_window, "ai_config", None) or {}
            action_obj["provider"] = str(ai_cfg.get("provider") or "ollama")
            action_obj["model"] = str(ai_cfg.get("model") or "")
            action_obj["save_to"] = "ai_response"
            action_obj["files"] = []

        if action_name == "Extract_Fields_with_AI":
            # The same defaults, plus the content source and an empty field
            # list the user fills in.
            ai_cfg = getattr(self.parent_window, "ai_config", None) or {}
            action_obj["provider"] = str(ai_cfg.get("provider") or "ollama")
            action_obj["model"] = str(ai_cfg.get("model") or "")
            action_obj["save_to"] = "ai_fields"
            action_obj["source"] = "page"
            action_obj["content"] = ""
            action_obj["files"] = []
            action_obj["fields"] = []

        edit_dialog = EditActionDialog(
            parent=self.parent_window,
            action_item=action_obj,
            is_new=True,
        )
        edit_dialog.present()
