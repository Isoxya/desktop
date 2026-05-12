# -*- coding: utf-8 -*-
"""Schema-driven widgets used by the action editor."""

import copy

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk

from webstudio.actions.registry import get_spec, param_options
from webstudio.actions.spec import ActionSpec, ParamType


SECTION_HINTS = {
    "AI": "The provider and model for this action. Empty uses AI Settings.",
    "Prompt": "Write @variable to insert a variable's value.",
    "Content": "What the model should read.",
    "Fields": "One field per line; a colon adds a description.",
    "Attachments": "Files sent to the model with the request.",
    "Output": "The variable the result is written to.",
}


class _View:
    """One setting's row, and the value it currently holds."""

    def __init__(self, dialog, param, value):
        self.dialog = dialog
        self.param = param
        self.value = value
        self.row = None
        self._callbacks = []

    def get(self):
        raise NotImplementedError

    def set_visible(self, visible):
        if self.row is not None:
            self.row.set_visible(bool(visible))

    def connect_changed(self, callback):
        self._callbacks.append(callback)

    def _emit(self):
        for callback in self._callbacks:
            callback()

class TextEntryView(_View):
    """A one-line text setting, including numbers and expressions."""

    def __init__(self, dialog, param, value):
        super().__init__(dialog, param, value)
        self.row = Adw.EntryRow(title=param.label)
        self.row.set_use_markup(False)
        self.row.set_text("" if value is None else str(value))
        self.row.set_show_apply_button(False)
        if param.type in (ParamType.INTEGER, ParamType.NUMBER):
            self.row.set_input_purpose(Gtk.InputPurpose.NUMBER)
        note = param.help or param.placeholder
        if note:
            self.row.set_tooltip_text(note)
        self.row.connect("changed", lambda *_: self._emit())

    def get(self):
        return self.row.get_text()

class TextView(_View):
    """A several-line setting, shown in an expander with a monospace option."""

    def __init__(self, dialog, param, value, height=150,
                 monospace=False, wrap=Gtk.WrapMode.WORD_CHAR):
        super().__init__(dialog, param, value)
        self.row = Adw.ExpanderRow(title=param.label)
        self.row.set_use_markup(False)
        if param.help or param.placeholder:
            self.row.set_subtitle(param.help or param.placeholder)
        self.row.set_title_lines(2)
        self.row.set_subtitle_lines(3)
        self.row.set_expanded(True)

        self.text_view = Gtk.TextView()
        self.text_view.set_wrap_mode(wrap)
        self.text_view.set_monospace(monospace)
        self.text_view.set_top_margin(8)
        self.text_view.set_bottom_margin(8)
        self.text_view.set_left_margin(8)
        self.text_view.set_right_margin(8)
        self.buffer = self.text_view.get_buffer()
        self.buffer.set_text("" if value is None else str(value))

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(self.text_view)
        scrolled.set_size_request(-1, height)
        scrolled.add_css_class("code-editor-frame")

        self.hint = None
        self.hint_text = param.placeholder or ""
        if self.hint_text:
            self.hint = Gtk.Label(label=self.hint_text)
            self.hint.set_halign(Gtk.Align.START)
            self.hint.set_valign(Gtk.Align.START)
            self.hint.set_margin_start(14)
            self.hint.set_margin_top(14)
            self.hint.set_can_focus(False)
            self.hint.set_can_target(False)
            self.hint.set_selectable(False)
            self.hint.add_css_class("dim-label")
            if monospace:
                self.hint.add_css_class("monospace")
            overlay = Gtk.Overlay()
            overlay.set_child(scrolled)
            overlay.add_overlay(self.hint)
            self.row.set_child(overlay)
        else:
            self.row.set_child(scrolled)

        self.buffer.connect("changed", self._on_changed)
        self._update_hint()

    def _update_hint(self):
        if self.hint is not None:
            start = self.buffer.get_start_iter()
            end = self.buffer.get_end_iter()
            self.hint.set_visible(self.buffer.get_text(start, end, True) == "")

    def _on_changed(self, _buffer):
        self._update_hint()
        self._emit()

    def get(self):
        return self.buffer.get_text(
            self.buffer.get_start_iter(), self.buffer.get_end_iter(), True)

class FieldsView(TextView):
    """The AI field list, edited as text and stored as name/hint objects."""

    def __init__(self, dialog, param, value):
        from webstudio.ai.prompts import format_field_lines, parse_field_lines

        self._parse_fields = parse_field_lines
        if isinstance(value, str):
            text = value
        else:
            text = format_field_lines(value or [])
        super().__init__(dialog, param, text, height=140)
        self._update_summary()

    def _update_summary(self):
        fields = self._parse_fields(super().get())
        if fields:
            names = [str(field.get("name") or "") for field in fields]
            names = [name for name in names if name]
            self.row.set_subtitle(
                f"{len(names)} field(s): {', '.join(names)}"
                if names else param_summary(self.param))
        else:
            self.row.set_subtitle("No fields yet")

    def _on_changed(self, _buffer):
        self._update_hint()
        self._update_summary()
        self._emit()

    def get(self):
        return self._parse_fields(super().get())

def param_summary(param):
    """The help text a row falls back to."""
    return param.help or param.placeholder or ""

class VariableView(_View):
    """A variable picked from the project, shown as a button."""

    def __init__(self, dialog, param, value):
        super().__init__(dialog, param, value)
        self.reference = str(value or "").strip().lstrip("@")
        self.row = Adw.ActionRow(title=param.label)
        self.row.set_use_markup(False)
        self.row.set_title_lines(2)
        if param.help:
            self.row.set_subtitle(param.help)

        self.button = Gtk.Button()
        self.button.add_css_class("flat")
        self.button.set_valign(Gtk.Align.CENTER)
        self.button.connect("clicked", self._pick)
        self.row.add_suffix(self.button)

        self.clear_button = None
        if not param.required and not param.default:
            self.clear_button = Gtk.Button(icon_name="edit-clear-symbolic")
            self.clear_button.add_css_class("flat")
            self.clear_button.set_valign(Gtk.Align.CENTER)
            self.clear_button.set_tooltip_text("Clear this variable")
            self.clear_button.connect("clicked", self._clear)
            self.row.add_suffix(self.clear_button)
        self._update_label()

    def _update_label(self):
        self.button.set_label(
            f"@{self.reference}" if self.reference else "Select variable…")

    def _pick(self, _button):
        allowed = self.param.accepts or None

        def on_selected(name):
            self.reference = str(name or "").strip().lstrip("@")
            self._update_label()
            self._emit()

        def on_created(name, _value):
            on_selected(name)

        self.dialog.pick_variable(allowed, on_selected, on_created)

    def _clear(self, _button):
        self.reference = ""
        self._update_label()
        self._emit()

    def get(self):
        if not self.reference:
            return ""
        if self.param.ref_prefix == "@":
            return f"@{self.reference}"
        return self.reference

class SelectView(_View):
    """A setting that is one of a fixed (or freshly fetched) list of words."""

    def __init__(self, dialog, param, value):
        super().__init__(dialog, param, value)
        self.row = Adw.ComboRow(title=param.label)
        self.row.set_use_markup(False)
        self.row.set_title_lines(2)
        if param.help:
            self.row.set_subtitle(param.help)
            self.row.set_use_subtitle(True)
        self.values, labels = dialog.option_pairs(param, value)
        self.row.set_model(Gtk.StringList.new(labels))
        self._select_value(value)
        self.row.connect("notify::selected", lambda *_: self._emit())

    def _select_value(self, value):
        current = "" if value is None else str(value)
        try:
            index = self.values.index(current)
        except ValueError:
            index = 0
        if index < 0 or index >= len(self.values):
            index = 0
        self.row.set_selected(index)

    def refresh(self):
        """Fetch the list again, keeping the chosen value if it still exists."""
        current = self.get()
        self.values, labels = self.dialog.option_pairs(self.param, current)
        self.row.set_model(Gtk.StringList.new(labels))
        self._select_value(current)

    def get(self):
        index = self.row.get_selected()
        if 0 <= index < len(self.values):
            return self.values[index]
        return ""

class SwitchView(_View):
    """A true/false setting."""

    def __init__(self, dialog, param, value):
        super().__init__(dialog, param, value)
        self.row = Adw.SwitchRow(title=param.label)
        self.row.set_use_markup(False)
        if param.help:
            self.row.set_subtitle(param.help)
        if isinstance(value, str):
            active = value.strip().lower() in ("1", "true", "yes", "on")
        else:
            active = bool(value)
        self.row.set_active(active)
        self.row.connect("notify::active", lambda *_: self._emit())

    def get(self):
        return self.row.get_active()

class AttachmentsView(_View):
    """A list of variables holding files, with attach and remove buttons."""

    def __init__(self, dialog, param, value):
        super().__init__(dialog, param, value)
        self.names = []
        if isinstance(value, str):
            value = [line for line in value.splitlines() if line.strip()]
        for item in value or []:
            clean = str(item).strip().lstrip("@")
            if clean and clean not in self.names:
                self.names.append(clean)

        self.row = Adw.ExpanderRow(title=param.label)
        self.row.set_use_markup(False)
        self.row.set_expanded(True)
        self.list_box = Gtk.ListBox()
        self.list_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self.list_box.add_css_class("boxed-list")
        self.row.set_child(self.list_box)

        self.attach_button = Gtk.Button(label="Attach…")
        self.attach_button.add_css_class("flat")
        self.attach_button.set_valign(Gtk.Align.CENTER)
        self.attach_button.set_tooltip_text(
            "Attach a variable holding a file or a folder")
        self.attach_button.connect("clicked", self._attach)
        self.row.add_suffix(self.attach_button)
        self._rebuild()

    def _rebuild(self):
        while child := self.list_box.get_first_child():
            self.list_box.remove(child)
        if not self.names:
            empty = Adw.ActionRow(title="No files attached")
            empty.set_use_markup(False)
            empty.set_subtitle("Use Attach… to add a variable holding a file.")
            self.list_box.append(empty)
        for name in self.names:
            row = Adw.ActionRow()
            row.set_use_markup(False)
            row.set_title(f"@{name}")
            remove = Gtk.Button(icon_name="user-trash-symbolic")
            remove.add_css_class("flat")
            remove.set_valign(Gtk.Align.CENTER)
            remove.set_tooltip_text("Remove this attachment")
            remove.connect("clicked", lambda _b, n=name: self._remove(n))
            row.add_suffix(remove)
            self.list_box.append(row)
        count = len(self.names)
        self.row.set_subtitle(
            f"{count} file{'s' if count != 1 else ''} attached"
            if count else "No files attached")

    def _attach(self, _button):
        def on_selected(name):
            clean = str(name or "").strip().lstrip("@")
            if clean and clean not in self.names:
                self.names.append(clean)
            self._rebuild()
            self._emit()

        def on_created(name, _value):
            on_selected(name)

        self.dialog.pick_variable((str, list), on_selected, on_created)

    def _remove(self, name):
        if name in self.names:
            self.names.remove(name)
        self._rebuild()
        self._emit()

    def get(self):
        return list(self.names)
