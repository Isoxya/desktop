# -*- coding: utf-8 -*-
"""Build an action dialog from the action catalog.

Every form here is made from the schema: one row per setting, the widget the
setting's type asks for, and the groups, help and show/hide rules the setting
declares.  A leaf action that wants a hand-written presentation can name a
``widget`` in its setting; the dialog then uses that small editor instead of
the default one.

The form never changes the project itself.  When Save is pressed it builds
the action, writes it as a command line, and gives that line to the command
engine -- the same ``actions/add`` / ``actions/edit`` path the palette uses.
Validation, undo, ids, saving and the shape of the action therefore live in
one place only.
"""

import copy
import re

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402

from webstudio import command_handlers, commands  # noqa: E402
from webstudio.actions.catalog import (  # noqa: E402
    ActionSpec, ParamType, get_spec, param_options,
)


# --------------------------------------------------------------------------- #
# The two hand-written settings
# --------------------------------------------------------------------------- #
MATH_OPERATORS = ("+", "-", "*")
MATH_LABELS = {
    "+": "Addition (+)",
    "-": "Subtraction (-)",
    "*": "Multiplication (*)",
}

CONDITION_OPERATORS = ("==", "!=", ">", "<", ">=", "<=")
CONDITION_LABELS = {
    "==": "Equal to (==)",
    "!=": "Not equal to (!=)",
    ">": "Bigger than (>)",
    "<": "Smaller than (<)",
    ">=": "Bigger or equal (>=)",
    "<=": "Smaller or equal (<=)",
}

# The operators are tried longest first so ">=" is not read as ">".
_CONDITION_RE = re.compile(r"^\s*(.*?)\s+(==|!=|>=|<=|>|<)\s+(.*?)\s*$", re.S)

SECTION_HINTS = {
    "AI": "The provider and model for this action. Empty uses AI Settings.",
    "Prompt": "Write @variable to insert a variable's value.",
    "Content": "What the model should read.",
    "Fields": "One field per line; a colon adds a description.",
    "Attachments": "Files sent to the model with the request.",
    "Output": "The variable the result is written to.",
}


def split_assignment(text):
    """``"total = @price + 5"`` -> ``("total", "+", "@price", "5")``."""
    text = str(text or "")
    left, separator, right = text.partition("=")
    if not separator:
        return "", "+", "", ""
    target = left.strip()
    for operator in MATH_OPERATORS:
        marker = f" {operator} "
        if marker in right:
            first, second = right.split(marker, 1)
            return target, operator, first.strip(), second.strip()
    # Older lines sometimes wrote "a+b" without spaces.  The operator still
    # has to have a value on both sides, so a leading minus stays a number.
    for operator in MATH_OPERATORS:
        index = right.find(operator)
        if index > 0:
            first, second = right[:index], right[index + 1:]
            if first.strip() and second.strip():
                return (target, operator, first.strip(), second.strip())
    return target, "+", right.strip(), ""


def build_assignment(target, operator, first, second):
    """The stored form of a math operation, or "" when there is no target."""
    target = str(target or "").strip().lstrip("@")
    if not target:
        return ""
    operator = operator if operator in MATH_OPERATORS else "+"
    first = str(first or "").strip() or "0"
    second = str(second or "").strip() or "0"
    return f"{target} = {first} {operator} {second}"


def split_condition(text):
    """``"@count > 3"`` -> ``("count", ">", "3")``.

    Quotes around the right side are removed so the value can be edited and
    written back with the quoting that suits it.
    """
    text = str(text or "")
    match = _CONDITION_RE.match(text)
    if not match:
        # Older lines sometimes wrote "@count>3" without spacing.  The
        # fallback still prefers the longer operators (">=" before ">").
        match = re.match(
            r"^\s*(.*?)\s*(==|!=|>=|<=|>|<)\s*(.*?)\s*$", text, re.S)
    if not match:
        return "", "==", ""
    left, operator, right = match.groups()
    return (left.strip().lstrip("@"), operator, right.strip().strip("'\""))


def _is_number(text):
    try:
        float(text)
        return True
    except (TypeError, ValueError):
        return False


def build_condition(reference, operator, value):
    """The stored form of a comparison, or "" when there is no variable."""
    reference = str(reference or "").strip().lstrip("@")
    if not reference:
        return ""
    operator = operator if operator in CONDITION_OPERATORS else "=="
    value = str(value or "").strip()
    left = f"@{reference}"
    if value.startswith("@"):
        return f"{left} {operator} {value}"
    if value.lower() in ("true", "false", "none", "null") or _is_number(value):
        return f"{left} {operator} {value}"
    return f"{left} {operator} '{value}'"


# --------------------------------------------------------------------------- #
# A row, and the small set of ways a value can be shown
# --------------------------------------------------------------------------- #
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
        from webstudio.ai import format_field_lines, parse_field_lines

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


class _ListRowBox(Gtk.Box):
    """A small boxed list used inside the two hand-written expanders."""

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.list_box = Gtk.ListBox()
        self.list_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self.list_box.add_css_class("boxed-list")
        self.append(self.list_box)

    def add(self, row):
        self.list_box.append(row)


class MathView(_View):
    """``target = first op second``, written as three controls."""

    def __init__(self, dialog, param, value):
        super().__init__(dialog, param, value)
        target, operator, first, second = split_assignment(value)
        self.target = target

        self.row = Adw.ExpanderRow(title=param.label)
        self.row.set_use_markup(False)
        self.row.set_subtitle(param.help or "target = first + second")
        self.row.set_expanded(True)

        content = _ListRowBox()

        self.target_row = Adw.ActionRow(title="Save into variable")
        self.target_row.set_subtitle("A whole number or a decimal")
        self.target_button = Gtk.Button()
        self.target_button.add_css_class("flat")
        self.target_button.set_valign(Gtk.Align.CENTER)
        self.target_button.connect("clicked", self._pick_target)
        self.target_row.add_suffix(self.target_button)
        content.add(self.target_row)
        self._update_target_label()

        self.operator_row = Adw.ComboRow(title="Operation")
        self.operator_values = list(MATH_OPERATORS)
        self.operator_row.set_model(Gtk.StringList.new(
            [MATH_LABELS[item] for item in self.operator_values]))
        try:
            self.operator_row.set_selected(self.operator_values.index(operator))
        except ValueError:
            self.operator_row.set_selected(0)
        self.operator_row.connect("notify::selected", lambda *_: self._emit())
        content.add(self.operator_row)

        self.first_row = Adw.EntryRow(title="First value / @variable")
        self.first_row.set_text(first)
        self.first_row.connect("changed", lambda *_: self._emit())
        content.add(self.first_row)

        self.second_row = Adw.EntryRow(title="Second value / @variable")
        self.second_row.set_text(second)
        self.second_row.connect("changed", lambda *_: self._emit())
        content.add(self.second_row)

        self.row.set_child(content)

    def _update_target_label(self):
        self.target_button.set_label(
            f"@{self.target}" if self.target else "Select variable…")

    def _pick_target(self, _button):
        def on_selected(name):
            self.target = str(name or "").strip().lstrip("@")
            self._update_target_label()
            self._emit()

        def on_created(name, _value):
            on_selected(name)

        self.dialog.pick_variable((int, float), on_selected, on_created)

    def get(self):
        index = self.operator_row.get_selected()
        operator = (self.operator_values[index]
                    if 0 <= index < len(self.operator_values) else "+")
        return build_assignment(
            self.target, operator,
            self.first_row.get_text(), self.second_row.get_text())


class ConditionView(_View):
    """``@variable op value``, written as three controls."""

    def __init__(self, dialog, param, value):
        super().__init__(dialog, param, value)
        reference, operator, compared = split_condition(value)
        self.reference = reference

        self.row = Adw.ExpanderRow(title=param.label)
        self.row.set_use_markup(False)
        self.row.set_subtitle(param.help or "left operator right")
        self.row.set_expanded(True)

        content = _ListRowBox()

        self.variable_row = Adw.ActionRow(title="Variable to evaluate")
        self.variable_button = Gtk.Button()
        self.variable_button.add_css_class("flat")
        self.variable_button.set_valign(Gtk.Align.CENTER)
        self.variable_button.connect("clicked", self._pick_variable)
        self.variable_row.add_suffix(self.variable_button)
        content.add(self.variable_row)
        self._update_variable_label()

        self.operator_row = Adw.ComboRow(title="Comparison")
        self.operator_values = list(CONDITION_OPERATORS)
        self.operator_row.set_model(Gtk.StringList.new(
            [CONDITION_LABELS[item] for item in self.operator_values]))
        try:
            self.operator_row.set_selected(self.operator_values.index(operator))
        except ValueError:
            self.operator_row.set_selected(0)
        self.operator_row.connect("notify::selected", lambda *_: self._emit())
        content.add(self.operator_row)

        self.value_row = Adw.EntryRow(title="Value to compare against / @variable")
        self.value_row.set_text(compared)
        self.value_row.connect("changed", lambda *_: self._emit())
        content.add(self.value_row)

        self.row.set_child(content)

    def _update_variable_label(self):
        self.variable_button.set_label(
            f"@{self.reference}" if self.reference else "Select variable…")

    def _pick_variable(self, _button):
        def on_selected(name):
            self.reference = str(name or "").strip().lstrip("@")
            self._update_variable_label()
            self._emit()

        def on_created(name, _value):
            on_selected(name)

        self.dialog.pick_variable(None, on_selected, on_created)

    def get(self):
        index = self.operator_row.get_selected()
        operator = (self.operator_values[index]
                    if 0 <= index < len(self.operator_values) else "==")
        return build_condition(
            self.reference, operator, self.value_row.get_text())


# --------------------------------------------------------------------------- #
# The dialog
# --------------------------------------------------------------------------- #
class ActionDialog(Adw.Window):
    """A schema-built form that saves by running a command."""

    def __init__(self, parent, action_item, is_new=False, target_list=None,
                 **_ignored):
        super().__init__(transient_for=parent, modal=True)
        self.parent_window = parent
        self.action_item = (copy.deepcopy(action_item)
                            if isinstance(action_item, dict) else {})
        self.is_new = bool(is_new)
        self.target_list = (target_list if target_list is not None
                            else getattr(parent, "active_parent_list", None))
        name = str(self.action_item.get("name") or "")
        self.spec = get_spec(name)
        if self.spec is None:
            self.spec = ActionSpec(
                name=name, group="", summary="This action is not in the catalog.")
        self.initial_action = commands.action_with_settings(
            parent, self.action_item, {})
        for param in self.spec.params:
            if param.key not in self.initial_action:
                self.initial_action[param.key] = copy.deepcopy(param.default)

        self.views = {}
        self.option_views = []
        self._build_window()
        self._build_form()
        self._update_preview()

    # -- the frame ---------------------------------------------------------- #
    def _build_window(self):
        self.set_default_size(560, -1)
        self.set_size_request(520, 220)
        self.set_title(
            f"{'Configure & Add' if self.is_new else 'Configure'}: "
            f"{self.spec.name}")

        toolbar = Adw.ToolbarView()
        self.set_content(toolbar)
        toolbar.add_top_bar(Adw.HeaderBar())

        self.scrolled = Gtk.ScrolledWindow()
        self.scrolled.set_vexpand(True)
        self.scrolled.set_max_content_height(650)
        self.scrolled.set_propagate_natural_height(True)
        toolbar.set_content(self.scrolled)

        self.content = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.content.set_margin_top(20)
        self.content.set_margin_bottom(20)
        self.content.set_margin_start(20)
        self.content.set_margin_end(20)
        self.scrolled.set_child(self.content)

        self.error_label = Gtk.Label()
        self.error_label.set_wrap(True)
        self.error_label.set_xalign(0.0)
        self.error_label.add_css_class("error")
        self.error_label.set_visible(False)
        self.content.append(self.error_label)

        summary = Gtk.Label(label=self.spec.summary)
        summary.set_wrap(True)
        summary.set_xalign(0.0)
        summary.add_css_class("dim-label")
        self.content.append(summary)

        if self.spec.danger:
            warning = Gtk.Label(
                label=self.spec.notes
                or "This action can run code, delete data or spend money.")
            warning.set_wrap(True)
            warning.set_xalign(0.0)
            warning.add_css_class("warning")
            self.content.append(warning)

    def _build_form(self):
        groups = {}
        for param in self.spec.params:
            section = param.section or "Settings"
            if section not in groups:
                group = Adw.PreferencesGroup()
                group.set_title(section)
                hint = SECTION_HINTS.get(section)
                if hint:
                    group.set_description(hint)
                groups[section] = group
                self.content.append(group)
                if section == "AI":
                    self._add_ai_settings_button(group)
            view = self._make_view(param, self.initial_action.get(param.key))
            self.views[param.key] = view
            groups[section].add(view.row)
            view.connect_changed(self._on_changed)

        if not self.spec.params:
            group = Adw.PreferencesGroup()
            row = Adw.ActionRow(title="No configuration needed")
            row.set_subtitle(self.spec.summary)
            group.add(row)
            self.content.append(group)

        self._build_preview()
        self._build_buttons()
        self._refresh_visibility()

    def _build_preview(self):
        group = Adw.PreferencesGroup()
        self.preview_row = Adw.ExpanderRow(
            title="Command", subtitle="The command this form will run")
        self.preview_row.set_expanded(False)
        view = Gtk.TextView()
        view.set_monospace(True)
        view.set_editable(False)
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.set_top_margin(8)
        view.set_bottom_margin(8)
        view.set_left_margin(8)
        view.set_right_margin(8)
        self.preview_buffer = view.get_buffer()
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(view)
        scrolled.set_size_request(-1, 100)
        scrolled.add_css_class("code-editor-frame")
        self.preview_row.set_child(scrolled)
        group.add(self.preview_row)
        self.content.append(group)

    def _build_buttons(self):
        buttons = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.set_halign(Gtk.Align.END)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda _b: self.close())
        save = Gtk.Button(
            label="Add Action" if self.is_new else "Save Changes")
        save.add_css_class("suggested-action")
        save.add_css_class("pill")
        save.connect("clicked", self.on_save_clicked)
        buttons.append(cancel)
        buttons.append(save)
        self.content.append(buttons)

    # -- the rows ----------------------------------------------------------- #
    def _make_view(self, param, value):
        if param.widget == "math":
            return MathView(self, param, value)
        if param.widget == "condition":
            return ConditionView(self, param, value)
        if param.type is ParamType.FIELD_LIST:
            return FieldsView(self, param, value)
        if param.type is ParamType.FILE_LIST:
            return AttachmentsView(self, param, value)
        if param.type is ParamType.VARIABLE:
            return VariableView(self, param, value)
        if param.type is ParamType.BOOLEAN:
            return SwitchView(self, param, value)
        if param.type in (ParamType.SELECT, ParamType.KEY):
            if param_options(param) or param.options_from:
                view = SelectView(self, param, value)
                self.option_views.append(view)
                return view
            return TextEntryView(self, param, value)
        if param.type is ParamType.CODE:
            return TextView(self, param, value, height=220,
                            monospace=True, wrap=Gtk.WrapMode.NONE)
        if param.type is ParamType.JSON:
            return TextView(self, param, value, height=150, monospace=True)
        if param.type is ParamType.MULTILINE:
            return TextView(self, param, value, height=150)
        return TextEntryView(self, param, value)

    def option_pairs(self, param, value):
        """The values and readable labels of a fixed list."""
        current = "" if value is None else str(value)

        if param.options_from == "ai.models":
            cfg = getattr(self.parent_window, "ai_config", None) or {}
            models = []
            for name in (cfg.get("available_models") or []):
                name = str(name)
                if name and name not in models:
                    models.append(name)
            if current and current not in models:
                models.insert(0, current)
            return ([""] + models,
                    [param.empty_label or "Use AI Settings"] + models)

        values = [str(item) for item in param_options(param)]
        label_map = param.option_labels
        if callable(label_map):
            try:
                label_map = label_map()
            except Exception:
                label_map = {}
        if not isinstance(label_map, dict):
            label_map = {}
        if current and current not in values:
            values.insert(0, current)
        labels = [str(label_map.get(item, item)) for item in values]

        # A list that may be left alone gets a "use the default" choice.  A
        # required list with no value and no default gets a "choose" choice,
        # so the command engine can say what is missing.
        needs_blank = (not param.required
                       or (not current and not param.default))
        if needs_blank:
            values.insert(0, "")
            labels.insert(0, param.empty_label or (
                "Use the default" if not param.required else "Choose…"))
        if not values:
            return [""], [param.empty_label or "Choose…"]
        return values, labels

    # -- showing and hiding ------------------------------------------------- #
    def _refresh_visibility(self):
        values = {key: view.get() for key, view in self.views.items()}
        for param in self.spec.params:
            if not param.visible_when:
                continue
            visible = True
            for key, allowed in param.visible_when:
                if isinstance(allowed, str):
                    allowed = (allowed,)
                if values.get(key) not in allowed:
                    visible = False
                    break
            view = self.views.get(param.key)
            if view is not None:
                view.set_visible(visible)

    def _on_changed(self):
        self.error_label.set_visible(False)
        self._refresh_visibility()
        self._update_preview()

    # -- AI settings -------------------------------------------------------- #
    def _add_ai_settings_button(self, group):
        parent = self.parent_window
        if parent is None or not hasattr(parent, "open_settings_window"):
            return
        button = Gtk.Button(label="AI Settings…")
        button.add_css_class("flat")
        button.set_valign(Gtk.Align.CENTER)
        button.set_tooltip_text(
            "Provider, model and the options sent with every request")
        button.connect("clicked", self._open_ai_settings)
        group.set_header_suffix(button)

    def _open_ai_settings(self, _button):
        parent = self.parent_window
        if parent is None or not hasattr(parent, "open_settings_window"):
            return
        self.hide()
        try:
            window = parent.open_settings_window("ai_settings")
        except Exception:
            self.show()
            return
        if window is None or not hasattr(window, "connect"):
            self.show()
            return

        def on_closed(*_args):
            def restore():
                for view in self.option_views:
                    if view.param.options_from == "ai.models":
                        view.refresh()
                self.show()
                return False
            GLib.idle_add(restore)
            return False

        window.connect("close-request", on_closed)

    # -- the result --------------------------------------------------------- #
    def collect_action(self):
        """The action the form currently describes."""
        action = {"name": self.spec.name}
        if not self.is_new:
            action["id"] = str(
                self.initial_action.get("id")
                or self.action_item.get("id") or "")
        for param in self.spec.params:
            view = self.views.get(param.key)
            action[param.key] = (
                view.get() if view is not None
                else self.initial_action.get(param.key, param.default))
        return action

    def _update_preview(self):
        try:
            line = commands.action_command(
                self.collect_action(), is_new=self.is_new)
        except commands.CommandError as exc:
            line = f"(not ready: {exc})"
        self.preview_buffer.set_text(line)

    def _show_error(self, message):
        self.error_label.set_text(message)
        self.error_label.set_visible(True)
        adjustment = self.scrolled.get_vadjustment()
        if adjustment is not None:
            adjustment.set_value(0)

    def on_save_clicked(self, _button):
        """Run the command the form describes; the engine owns the change."""
        self.error_label.set_visible(False)
        try:
            action = self.collect_action()
            line = commands.action_command(action, is_new=self.is_new)
            context = {"target_list": self.target_list} if self.is_new else {}
            message = command_handlers.carry_out(
                self.parent_window, line, context=context)
        except commands.CommandError as exc:
            self._show_error(str(exc))
            return

        changed = context.get("added_action") or context.get("edited_action")
        if changed is not None:
            try:
                self.parent_window.flash_action = changed
                self.parent_window.rebuild_list_box()
            except Exception:
                pass
        if message and hasattr(self.parent_window, "command_said"):
            self.parent_window.command_said(message)
        self.close()

    # -- picking a variable ------------------------------------------------- #
    def pick_variable(self, allowed_types, on_selected, on_created=None):
        """Open the project's variable picker.

        The picker lives with the editor it grew up in; it is imported here
        so the builder itself stays a plain renderer of the schema.
        """
        from webstudio.actions.editor import VariableSelectorPopup

        popup = VariableSelectorPopup(
            parent_edit_dialog=self,
            allowed_types=allowed_types,
            on_variable_selected=on_selected,
            on_variable_created=on_created or (lambda _name, _value: None),
        )
        popup.present()
