# -*- coding: utf-8 -*-
"""Hand-written math and condition widgets for the action editor."""

import re

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from webstudio.actions.runtime.expressions import validate_expression
from webstudio.actions.runtime.values import split_set_assignment
from webstudio.actions.ui.dialog_views import _View


MATH_OPERATORS = ("+", "-", "*", "/", "%")
MATH_LABELS = {
    "+": "Addition (+)",
    "-": "Subtraction (-)",
    "*": "Multiplication (*)",
    "/": "Division (/)",
    "%": "Remainder (%)",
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


class _ExpanderRows:
    """Adds rows to an Adw.ExpanderRow's expanded content.

    ``Adw.ExpanderRow`` owns the list of child rows itself; calling
    ``Gtk.ListBoxRow.set_child`` on it would replace the header instead of
    adding content.  This small adapter keeps the view code readable.
    """

    def __init__(self, expander):
        self.expander = expander

    def add(self, row):
        self.expander.add_row(row)

    def append(self, widget):
        wrapper = Gtk.ListBoxRow()
        wrapper.set_child(widget)
        wrapper.set_activatable(False)
        wrapper.set_selectable(False)
        self.expander.add_row(wrapper)

class MathView(_View):
    """``target = first op second``, written as three controls."""

    def __init__(self, dialog, param, value):
        super().__init__(dialog, param, value)
        target, operator, first, second = split_assignment(value)
        self.target = target

        self.row = Adw.ExpanderRow(title=param.label)
        self.row.set_use_markup(False)

        content = _ExpanderRows(self.row)

        self.target_row = Adw.ActionRow(title="Save into variable")
        self.target_row.set_subtitle("A whole number or a decimal number")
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

        self.row.set_expanded(True)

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

        content = _ExpanderRows(self.row)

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

        self.row.set_expanded(True)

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


class ExpressionView(_View):
    """A raw expression with live syntax feedback."""

    def __init__(self, dialog, param, value):
        super().__init__(dialog, param, value)
        self.row = Adw.ExpanderRow(title=param.label)
        self.row.set_use_markup(False)
        self.row.set_subtitle_lines(4)

        content = _ExpanderRows(self.row)
        self.entry = Adw.EntryRow(title="Expression")
        self.entry.set_text("" if value is None else str(value))
        self.entry.connect("changed", lambda *_: self._changed())
        content.add(self.entry)

        self.status = Gtk.Label()
        self.status.set_wrap(True)
        self.status.set_xalign(0.0)
        self.status.set_margin_top(6)
        self.status.set_margin_bottom(6)
        self.status.set_margin_start(12)
        self.status.set_margin_end(12)
        content.append(self.status)
        self.row.set_expanded(True)
        self._changed()

    def _changed(self):
        text = self.entry.get_text()
        problem = validate_expression(text) if text.strip() else None
        if problem:
            self.status.set_text(problem)
            self.status.set_visible(True)
            self.status.add_css_class("error")
        else:
            # The full explanation lives in the dialog's Documentation
            # expander; the inline status is only for a real syntax problem.
            self.status.set_text("")
            self.status.set_visible(False)
            self.status.remove_css_class("error")
        self._emit()

    def get(self):
        return self.entry.get_text()


class AssignmentView(_View):
    """``target = expression`` with a variable picker and live feedback."""

    def __init__(self, dialog, param, value):
        super().__init__(dialog, param, value)
        assignment = split_set_assignment(str(value or ""))
        if assignment is None:
            self.target, expression = "", str(value or "")
        else:
            self.target, expression = (
                assignment[0].strip().lstrip("@"),
                assignment[1].strip(),
            )

        self.row = Adw.ExpanderRow(title=param.label)
        self.row.set_use_markup(False)
        self.row.set_subtitle_lines(4)

        content = _ExpanderRows(self.row)
        self.target_row = Adw.ActionRow(title="Save into variable")
        self.target_button = Gtk.Button()
        self.target_button.add_css_class("flat")
        self.target_button.set_valign(Gtk.Align.CENTER)
        self.target_button.connect("clicked", self._pick_target)
        self.target_row.add_suffix(self.target_button)
        content.add(self.target_row)
        self._update_target_label()

        self.entry = Adw.EntryRow(title="Expression")
        self.entry.set_text(expression)
        self.entry.connect("changed", lambda *_: self._changed())
        content.add(self.entry)

        self.status = Gtk.Label()
        self.status.set_wrap(True)
        self.status.set_xalign(0.0)
        self.status.set_margin_top(6)
        self.status.set_margin_bottom(6)
        self.status.set_margin_start(12)
        self.status.set_margin_end(12)
        content.append(self.status)
        self.row.set_expanded(True)
        self._changed()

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

        self.dialog.pick_variable(None, on_selected, on_created)

    def _changed(self):
        text = self.entry.get_text()
        problem = validate_expression(text) if text.strip() else None
        if problem:
            self.status.set_text(problem)
            self.status.set_visible(True)
            self.status.add_css_class("error")
        else:
            # The full explanation lives in the dialog's Documentation
            # expander; the inline status is only for a real syntax problem.
            self.status.set_text("")
            self.status.set_visible(False)
            self.status.remove_css_class("error")
        self._emit()

    def get(self):
        if not self.target:
            return ""
        expression = self.entry.get_text().strip()
        return f"{self.target} = {expression}"
