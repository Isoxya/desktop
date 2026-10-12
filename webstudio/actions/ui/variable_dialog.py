# -*- coding: utf-8 -*-
"""Add/edit variable dialog."""

import mimetypes

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")

from gi.repository import Gtk, Adw, GLib, Gio, GdkPixbuf

from webstudio.ui.key_handling import close_on_escape
from webstudio import variables as variable_module
from webstudio.actions.ui.rows import (
    _NEW_ROW, _row_text, _row_value,
)
from webstudio.secrets import (
    SecretError, SecretRef, is_secret, secret_key, set_secret,
)
from webstudio.ui import file_dialogs
from webstudio.ui.shell.errors import report_status_error
from webstudio.variables.paging import (
    merge_dict_page, merge_list_page, page_slice,
)

from webstudio.ui.icons import Icon


def _fmt_size(num):
    try:
        num = float(num)
    except (TypeError, ValueError):
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.1f} {unit}" if unit != "B" else f"{int(num)} B"
    return f"{num:.1f} GB"


# Building one widget row per item freezes the window for large containers.
# Show the first page immediately and let the user load the rest on demand;
# items that were never materialized are preserved unchanged on save.
VARIABLE_DIALOG_PAGE_SIZE = 100


class AddOrEditVariableDialog(Adw.Window):
    def __init__(self, parent, var_type_idx, var_name="", var_val=None,
                 on_saved=None, is_container_item=False, name_exists=None,
                 allow_type_change=False, on_saved_type=None, promote=False):
        super().__init__(transient_for=parent, modal=True)
        close_on_escape(self)
        self.old_name = var_name
        self.on_saved = on_saved
        self.on_saved_type = on_saved_type
        self.var_type_idx = var_type_idx
        self.type_name = variable_module.type_from_menu(var_type_idx)
        self.is_container_item = is_container_item
        self.promote = bool(promote)
        # Callable that reports whether a name would overwrite a sibling.
        self.name_exists = name_exists
        # Type changes are only offered while creating a new top-level
        # variable.  Editing keeps the stored type fixed.  Promotion only
        # names an existing transient, so its type is not chosen here.
        self.allow_type_change = bool(allow_type_change) and not (
            var_name or is_container_item or self.promote)

        type_names = list(variable_module.TYPE_MENU_LABELS)
        type_label = (type_names[var_type_idx]
                      if 0 <= var_type_idx < len(type_names) else "Variable")

        if self.promote:
            mode_str = "Promote Transient Value"
        elif self.allow_type_change:
            mode_str = "Add Variable"
        elif var_name or is_container_item:
            mode_str = f"Edit Variable ({type_label})"
        else:
            mode_str = f"Add New {type_label} Variable"
        self.set_default_size(460, 260 if self.promote else 440)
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

        self.type_dropdown = None
        if self.allow_type_change:
            lbl_type = Gtk.Label(label="Variable Type:")
            lbl_type.set_halign(Gtk.Align.START)
            content_box.append(lbl_type)

            self.type_dropdown = Gtk.DropDown.new(
                Gtk.StringList.new(type_names), None)
            self.type_dropdown.set_selected(var_type_idx)
            self.type_dropdown.set_hexpand(True)
            content_box.append(self.type_dropdown)

        lbl_name = Gtk.Label(label="Variable Name:")
        lbl_name.set_halign(Gtk.Align.START)
        content_box.append(lbl_name)

        self.name_entry = Gtk.Entry()
        self.name_entry.set_placeholder_text("my_variable")
        self.name_entry.set_text(var_name)
        # A name is written into @references and conditions, where a space
        # would end it, so one is stored as an underscore.
        self.name_entry.set_tooltip_text('Spaces are stored as "_".')
        content_box.append(self.name_entry)

        # The type-specific controls live in their own box so selecting a new
        # type can swap them without rebuilding the name field or dialog.
        self.form_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=16)
        content_box.append(self.form_box)
        self._reset_type_form()
        if not self.promote:
            self._build_type_form(var_val)
        else:
            hint = Gtk.Label(
                label=("Choose the name for the normal variable. References "
                       "to this value will keep working."))
            hint.set_wrap(True)
            hint.set_xalign(0)
            hint.add_css_class("dim-label")
            content_box.append(hint)

        save_btn = Gtk.Button(
            label="Promote Variable" if self.promote else "Save Variable")
        save_btn.add_css_class("suggested-action")
        save_btn.add_css_class("pill")
        save_btn.set_margin_top(12)
        save_btn.connect("clicked", self.on_save_clicked)
        content_box.append(save_btn)

        if self.type_dropdown is not None:
            self.type_dropdown.connect(
                "notify::selected", self._on_type_selected)

    def _reset_type_form(self):
        """Remove the previous type's widgets and forget their state."""
        while child := self.form_box.get_first_child():
            self.form_box.remove(child)

        self.val_entry = None
        self.bool_dropdown = None
        self.secret_entry = None
        self.list_rows_container = None
        self.list_row_entries = []
        self._list_items = []
        self._list_next = 0
        self.list_show_more_btn = None
        self.dict_rows_container = None
        self.dict_row_entries = []
        self._dict_items = []
        self._dict_next = 0
        self.dict_show_more_btn = None
        self.selected_file = None
        self.file_preview_box = None
        self.replace_file_btn = None

    def _on_type_selected(self, dropdown, _pspec):
        selected = dropdown.get_selected()
        type_name = variable_module.type_from_menu(selected)
        if type_name == self.type_name:
            return
        self.var_type_idx = selected
        self.type_name = type_name
        self._reset_type_form()
        self._build_type_form(None)

    def _build_type_form(self, var_val):
        """Build the controls that match the dialog's current type."""
        box = self.form_box

        if self.type_name == "string":
            lbl_val = Gtk.Label(label="String Value:")
            lbl_val.set_halign(Gtk.Align.START)
            box.append(lbl_val)
            self.val_entry = Gtk.Entry()
            self.val_entry.set_placeholder_text("(string)")
            self.val_entry.set_text(str(var_val) if var_val is not None else "")
            box.append(self.val_entry)

        elif self.type_name == "integer":
            lbl_val = Gtk.Label(label="Whole number value:")
            lbl_val.set_halign(Gtk.Align.START)
            box.append(lbl_val)
            self.val_entry = Gtk.Entry()
            self.val_entry.set_placeholder_text("(whole number)")
            self.val_entry.set_text(str(var_val) if var_val is not None else "")
            box.append(self.val_entry)

        elif self.type_name == "float":
            lbl_val = Gtk.Label(label="Decimal number value:")
            lbl_val.set_halign(Gtk.Align.START)
            box.append(lbl_val)
            self.val_entry = Gtk.Entry()
            self.val_entry.set_placeholder_text("(decimal number)")
            self.val_entry.set_text(str(var_val) if var_val is not None else "")
            box.append(self.val_entry)

        elif self.type_name == "boolean":
            lbl_val = Gtk.Label(label="Boolean Value:")
            lbl_val.set_halign(Gtk.Align.START)
            box.append(lbl_val)

            bool_options = ["True", "False"]
            self.bool_dropdown = Gtk.DropDown.new(
                Gtk.StringList.new(bool_options), None)
            if isinstance(var_val, bool):
                self.bool_dropdown.set_selected(0 if var_val else 1)
            else:
                self.bool_dropdown.set_selected(0)
            box.append(self.bool_dropdown)

        elif self.type_name == "list":
            lbl_val = Gtk.Label(label="List Items:")
            lbl_val.set_halign(Gtk.Align.START)
            box.append(lbl_val)

            self.list_rows_container = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.append(self.list_rows_container)

            self.list_row_entries = []
            self._list_items = (
                list(var_val) if isinstance(var_val, list)
                else ([var_val] if var_val is not None else []))
            self._list_next = 0
            self.list_show_more_btn = Gtk.Button()
            self.list_show_more_btn.add_css_class("flat")
            self.list_show_more_btn.set_halign(Gtk.Align.START)
            self.list_show_more_btn.connect(
                "clicked", lambda b: self._show_list_page())
            self.list_show_more_btn.set_visible(False)
            box.append(self.list_show_more_btn)

            add_list_row_btn = Gtk.Button(icon_name=Icon.ADD)
            add_list_row_btn.set_tooltip_text("Add Item")
            add_list_row_btn.set_halign(Gtk.Align.START)
            add_list_row_btn.connect("clicked", lambda b: self.add_list_row(""))
            box.append(add_list_row_btn)

            if self._list_items:
                self._show_list_page()
            else:
                self.add_list_row("", placeholder=True)

        elif self.type_name == "dictionary":
            lbl_val = Gtk.Label(label="Dictionary Key-Value Pairs:")
            lbl_val.set_halign(Gtk.Align.START)
            box.append(lbl_val)

            self.dict_rows_container = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.append(self.dict_rows_container)

            self.dict_row_entries = []
            self._dict_items = (
                list(var_val.items()) if isinstance(var_val, dict) else [])
            self._dict_next = 0
            self.dict_show_more_btn = Gtk.Button()
            self.dict_show_more_btn.add_css_class("flat")
            self.dict_show_more_btn.set_halign(Gtk.Align.START)
            self.dict_show_more_btn.connect(
                "clicked", lambda b: self._show_dict_page())
            self.dict_show_more_btn.set_visible(False)
            box.append(self.dict_show_more_btn)

            add_dict_row_btn = Gtk.Button(icon_name=Icon.ADD)
            add_dict_row_btn.set_tooltip_text("Add Key-Value Pair")
            add_dict_row_btn.set_halign(Gtk.Align.START)
            add_dict_row_btn.connect(
                "clicked", lambda b: self.add_dict_row("", ""))
            box.append(add_dict_row_btn)

            if self._dict_items:
                self._show_dict_page()
            else:
                self.add_dict_row("", "", placeholder=True)

        elif self.type_name == "secret":
            lbl_val = Gtk.Label(label="Secret Name:")
            lbl_val.set_halign(Gtk.Align.START)
            box.append(lbl_val)
            self.val_entry = Gtk.Entry()
            self.val_entry.set_placeholder_text("api_key")
            self.val_entry.set_text(
                secret_key(var_val) if is_secret(var_val) else "")
            box.append(self.val_entry)

            note = Gtk.Label(
                label="The project stores only this name. The value lives in "
                      "the operating-system keyring or an environment "
                      "variable.")
            note.set_xalign(0)
            note.set_wrap(True)
            note.add_css_class("dim-label")
            box.append(note)

            lbl_secret = Gtk.Label(label="Secret Value:")
            lbl_secret.set_halign(Gtk.Align.START)
            box.append(lbl_secret)
            self.secret_entry = Gtk.PasswordEntry()
            self.secret_entry.set_show_peek_icon(True)
            self.secret_entry.set_tooltip_text(
                "Leave empty to keep the stored value")
            box.append(self.secret_entry)

            secret_hint = Gtk.Label(
                label="Leave empty to keep the stored value")
            secret_hint.set_xalign(0)
            secret_hint.set_wrap(True)
            secret_hint.add_css_class("dim-label")
            box.append(secret_hint)

        elif self.type_name == "file":
            lbl_val = Gtk.Label(label="File Value:")
            lbl_val.set_halign(Gtk.Align.START)
            box.append(lbl_val)

            self.selected_file = (
                var_val
                if isinstance(var_val, variable_module.FileValue) else None)
            # The file value is immutable until Save: the preview only shows
            # what will be stored, and the replace button swaps the whole
            # value rather than exposing a path.
            self.file_preview_box = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL, spacing=8)
            self.file_preview_box.add_css_class("ws-file-preview")
            box.append(self.file_preview_box)
            self._render_file_preview()

            self.replace_file_btn = Gtk.Button(
                label="Load another file…"
                if self.selected_file is not None else "Choose file…")
            self.replace_file_btn.connect("clicked", self.on_browse_clicked)
            box.append(self.replace_file_btn)

    def on_browse_clicked(self, button):
        file_dialogs.open_file(
            self, "Select File", on_picked=self.on_file_picked)

    def on_file_picked(self, path):
        try:
            self.selected_file = variable_module.file_from_path(path)
        except Exception as exc:
            self._show_error("Could Not Read File", str(exc))
            return
        if getattr(self, "replace_file_btn", None) is not None:
            self.replace_file_btn.set_label("Load another file…")
        self._render_file_preview()

    def _render_file_preview(self):
        """Show an image, a short text preview, or file metadata."""
        box = getattr(self, "file_preview_box", None)
        if box is None:
            return
        while child := box.get_first_child():
            box.remove(child)

        value = self.selected_file
        if value is None:
            empty = Gtk.Label(label="No file chosen yet.")
            empty.set_xalign(0)
            empty.add_css_class("dim-label")
            box.append(empty)
            return

        mime_type = mimetypes.guess_type(value.name)[0] or ""
        if mime_type.startswith("image/"):
            picture = self._preview_image(value)
            if picture is not None:
                box.append(picture)
        else:
            preview_text = self._preview_text(value, mime_type)
            if preview_text:
                preview = Gtk.Label(label=preview_text)
                preview.set_xalign(0)
                preview.set_wrap(True)
                preview.set_selectable(False)
                preview.add_css_class("ws-file-preview-text")
                box.append(preview)
            else:
                placeholder = Gtk.Label(label="No text preview available.")
                placeholder.set_xalign(0)
                placeholder.add_css_class("dim-label")
                box.append(placeholder)

        metadata = Gtk.Label(
            label=f"{value.name} · {_fmt_size(value.size)} · "
                  f"{mime_type or 'unknown type'}")
        metadata.set_xalign(0)
        metadata.set_wrap(True)
        metadata.add_css_class("dim-label")
        box.append(metadata)

    @staticmethod
    def _preview_image(value):
        """A bounded thumbnail; a huge image must not freeze the dialog."""
        try:
            data = value.read_bytes()
            stream = Gio.MemoryInputStream.new_from_bytes(
                GLib.Bytes.new(data))
            pixbuf = GdkPixbuf.Pixbuf.new_from_stream_at_scale(
                stream, 160, 120, True, None)
        except Exception:
            return None
        image = Gtk.Image.new_from_pixbuf(pixbuf)
        image.set_halign(Gtk.Align.START)
        return image

    @staticmethod
    def _preview_text(value, mime_type):
        """The first few readable lines of a text file, capped for safety."""
        looks_text = (mime_type.startswith("text/")
                      or mime_type in ("application/json", "application/xml")
                      or not mime_type)
        if not looks_text:
            return ""
        try:
            with value.open() as handle:
                raw = handle.read(400)
        except Exception:
            return ""
        text = raw.decode("utf-8", "ignore")
        lines = [line for line in text.splitlines()[:6]]
        return "\n".join(lines).strip()

    @staticmethod
    def _update_more_button(button, shown, total):
        remaining = total - shown
        if remaining <= 0:
            button.set_visible(False)
            return
        button.set_label(
            f"Show {min(remaining, VARIABLE_DIALOG_PAGE_SIZE)} more "
            f"({remaining} remaining)")
        button.set_visible(True)

    def _show_list_page(self):
        page, self._list_next = page_slice(
            self._list_items, self._list_next, VARIABLE_DIALOG_PAGE_SIZE)
        for item in page:
            self.add_list_row(_row_text(item), original=item)
        self._update_more_button(
            self.list_show_more_btn, self._list_next, len(self._list_items))

    def _show_dict_page(self):
        page, self._dict_next = page_slice(
            self._dict_items, self._dict_next, VARIABLE_DIALOG_PAGE_SIZE)
        for key, value in page:
            self.add_dict_row(str(key), _row_text(value), original=value)
        self._update_more_button(
            self.dict_show_more_btn, self._dict_next, len(self._dict_items))

    def add_list_row(self, item_str, original=_NEW_ROW, placeholder=False):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        entry = Gtk.Entry()
        entry.set_placeholder_text(
            "Text, number, true/false, or JSON for a list/dictionary")
        entry.set_text(item_str)
        entry.set_hexpand(True)
        entry._original_value = original
        entry._placeholder_row = placeholder

        del_btn = Gtk.Button(icon_name=Icon.DELETE)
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

        del_btn = Gtk.Button(icon_name=Icon.DELETE)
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

    def _show_error(self, heading, body):
        report_status_error(self, body, heading=heading)
        dialog = Adw.MessageDialog(
            transient_for=self, heading=heading, body=body)
        dialog.add_response("ok", "OK")
        dialog.present()
        return dialog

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
            self._show_error("Invalid Variable Name", problem)
            return

        # Adding/renaming onto an existing sibling would silently destroy it.
        if name and name != self.old_name and self.name_exists and self.name_exists(name):
            self._show_error(
                "Name Already Exists",
                f"'{name}' already exists here. Choose a different name "
                "instead of overwriting it.")
            return

        if self.promote:
            if self.on_saved is not None:
                self.on_saved(self.old_name, name, None)
            self.close()
            return

        try:
            if self.type_name == "string":
                parsed_val = str(self.val_entry.get_text())
            elif self.type_name == "integer":
                parsed_val = int(self.val_entry.get_text().strip())
            elif self.type_name == "float":
                parsed_val = float(self.val_entry.get_text().strip())
            elif self.type_name == "boolean":
                parsed_val = (self.bool_dropdown.get_selected() == 0)
            elif self.type_name == "list":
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
                # Items beyond the loaded page were never shown or edited, so
                # keep them exactly as they were.
                parsed_val = merge_list_page(
                    parsed_val, self._list_items[self._list_next:])
            elif self.type_name == "dictionary":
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
                # Keep unloaded pairs; an edited/new row wins on a collision.
                parsed_val = merge_dict_page(
                    parsed_val, self._dict_items[self._dict_next:])
            elif self.type_name == "secret":
                key = self.val_entry.get_text().strip()
                if not key:
                    raise variable_module.VariableError(
                        "A secret variable needs a secret name.")
                typed_value = self.secret_entry.get_text()
                if typed_value:
                    set_secret(key, typed_value)
                parsed_val = SecretRef(key)
            elif self.type_name == "file":
                parsed_val = self.selected_file
                if parsed_val is None:
                    raise variable_module.VariableError(
                        "Choose a file for this variable.")
            else:
                parsed_val = ""

            if self.on_saved_type is not None:
                self.on_saved_type(
                    self.old_name, name, parsed_val, self.type_name)
            elif self.on_saved:
                self.on_saved(self.old_name, name, parsed_val)
            self.close()
        except SecretError as e:
            self._show_error("Secret Storage", str(e))
        except Exception as e:
            self._show_error(
                "Invalid Format", f"Failed to parse variable value: {e}")
