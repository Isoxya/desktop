# -*- coding: utf-8 -*-
"""Schema-driven widgets used by the action editor."""


import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from webstudio.actions.spec import ParamType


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
        self.row.connect("changed", lambda *_: self._emit())

    def get(self):
        return self.row.get_text()


LOCATOR_VALUE_STRATEGIES = {
    "locator_value": "locator_strategy",
    "source_value": "source_strategy",
    "target_value": "target_strategy",
    # Take_Screenshot names its element fields differently.
    "target": "target_by",
}


class LocatorTextView(TextEntryView):
    """A selector value with a button that tests it on the live page.

    The test is deliberately read-only.  It never starts a browser or loads a
    page, and it uses the current frame context when a run has one.
    """

    def __init__(self, dialog, param, value):
        super().__init__(dialog, param, value)
        self.strategy_key = LOCATOR_VALUE_STRATEGIES.get(param.key, "")
        self._status_visible = False
        self.status_row = Adw.ActionRow()
        self.status_row.set_use_markup(False)
        self.status_row.set_title_lines(1)
        self.status_row.set_subtitle_lines(3)
        self.status_row.set_activatable(False)
        self.status_row.set_visible(False)
        self.extra_rows = [self.status_row]

        self.test_button = Gtk.Button(label="Test")
        self.test_button.add_css_class("flat")
        self.test_button.set_valign(Gtk.Align.CENTER)
        self.test_button.set_tooltip_text(
            "Check this literal selector against the page or frame already "
            "open in the Browser panel. Testing does not start a browser, "
            "navigate, or change the page.")
        self.test_button.connect("clicked", self._test_locator)
        self.row.add_suffix(self.test_button)
        self.row.connect("changed", self._on_value_changed)

    def set_visible(self, visible):
        super().set_visible(visible)
        if not hasattr(self, "status_row"):
            return
        if not visible:
            self._status_visible = False
            self.status_row.set_visible(False)
        else:
            self.status_row.set_visible(self._status_visible)

    def _on_value_changed(self, *_args):
        if self._status_visible:
            self._status_visible = False
            self.status_row.set_visible(False)

    def _show_status(self, title, subtitle):
        self.status_row.set_title(title)
        self.status_row.set_subtitle(subtitle)
        self._status_visible = True
        self.status_row.set_visible(True)

    def _test_locator(self, _button):
        from webstudio.browser.locator_probe import (
            LocatorProbeError, describe_probe, probe_locator,
        )

        value = self.get().strip()
        if not value:
            self._show_status(
                "Locator error", "Enter a locator value before testing.")
            return
        if value.startswith("@") and len(value) > 1:
            self._show_status(
                "Locator error",
                f"The locator is the variable {value}. Testing only resolves "
                "literal selectors; run the action to use a variable.")
            return

        strategy_view = self.dialog.views.get(self.strategy_key)
        strategy = strategy_view.get() if strategy_view is not None else ""
        if not strategy:
            self._show_status(
                "Locator error",
                "Choose an element selection method before testing.")
            return

        self.test_button.set_sensitive(False)
        try:
            result = probe_locator(
                self.dialog.parent_window, strategy, value)
        except LocatorProbeError as exc:
            self._show_status("Locator error", str(exc))
        except Exception as exc:  # Keep a backend failure visible, not silent.
            self._show_status(
                "Locator error", f"{type(exc).__name__}: {exc}")
        else:
            title, subtitle = describe_probe(result)
            self._show_status(title, subtitle)
        finally:
            self.test_button.set_sensitive(True)


class TextView(_View):
    """A several-line setting, shown in an expander with a monospace option."""

    def __init__(self, dialog, param, value, height=150,
                 monospace=False, wrap=Gtk.WrapMode.WORD_CHAR):
        super().__init__(dialog, param, value)
        self.row = Adw.ExpanderRow(title=param.label)
        self.row.set_use_markup(False)
        self.row.set_title_lines(2)
        self.row.set_subtitle_lines(3)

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
            content = overlay
        else:
            content = scrolled

        wrapper = Gtk.ListBoxRow()
        wrapper.set_child(content)
        wrapper.set_activatable(False)
        wrapper.set_selectable(False)
        self.row.add_row(wrapper)
        self.row.set_expanded(True)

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
                if names else "No named fields yet")
        else:
            self.row.set_subtitle("No fields yet")

    def _on_changed(self, _buffer):
        self._update_hint()
        self._update_summary()
        self._emit()

    def get(self):
        return self._parse_fields(super().get())

class VariableView(_View):
    """A variable picked from the project, or a dynamic path expression."""

    def __init__(self, dialog, param, value):
        super().__init__(dialog, param, value)
        raw = str(value or "").strip()
        self.reference = "" if raw.startswith("=") else raw.lstrip("@")
        self.expression = self._expression_text(raw)
        self._syncing = False
        self.row = Adw.ActionRow(title=param.label)
        self.row.set_use_markup(False)
        self.row.set_title_lines(2)

        self.entry = None
        if param.allow_expression:
            self.entry = Gtk.Entry()
            self.entry.set_placeholder_text('= "item_" + @index')
            self.entry.set_width_chars(22)
            self.entry.set_valign(Gtk.Align.CENTER)
            self.entry.set_hexpand(True)
            self.entry.set_text(
                self.expression if self.expression
                else (f"@{self.reference}" if self.reference else ""))
            self.entry.connect("changed", self._on_text_changed)

        self.button = Gtk.Button(icon_name="pan-down-symbolic")
        self.button.set_valign(Gtk.Align.CENTER)
        self.button.set_tooltip_text("Select or create a variable")
        self.button.connect("clicked", self._pick)

        self.picker = None
        if self.entry is not None:
            # The entry and picker share one frame; the selected variable is
            # visible in the entry, so the button is icon-only.
            self.picker = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
            self.picker.add_css_class("linked")
            self.picker.set_valign(Gtk.Align.CENTER)
            self.picker.append(self.entry)
            self.picker.append(self.button)
            self.row.add_suffix(self.picker)
        else:
            self.button.add_css_class("flat")
            self.row.add_suffix(self.button)

        self.clear_button = None
        if not param.required and not param.default:
            self.clear_button = Gtk.Button(icon_name="edit-clear-symbolic")
            self.clear_button.add_css_class("flat")
            self.clear_button.set_valign(Gtk.Align.CENTER)
            self.clear_button.set_tooltip_text("Clear this variable")
            self.clear_button.connect("clicked", self._clear)
            self.row.add_suffix(self.clear_button)

    @staticmethod
    def _expression_text(value):
        text = str(value or "").strip()
        return text if text.startswith("=") else ""

    def _on_text_changed(self, entry):
        if self._syncing:
            return
        text = entry.get_text().strip()
        if text.startswith("="):
            self.expression = text
            self.reference = ""
        else:
            self.expression = ""
            self.reference = text.lstrip("@").strip()
        self._emit()

    def _set_value(self, value):
        self._syncing = True
        try:
            if self.entry is not None:
                self.entry.set_text(value)
            text = str(value or "").strip()
            if text.startswith("="):
                self.expression = text
                self.reference = ""
            else:
                self.expression = ""
                self.reference = text.lstrip("@").strip()
        finally:
            self._syncing = False
        self._emit()

    def _pick(self, _button):
        allowed = self.param.accepts or None

        def on_selected(name):
            clean = str(name or "").strip().lstrip("@")
            prefix = "@" if self.param.ref_prefix == "@" else ""
            self._set_value(f"{prefix}{clean}")

        def on_created(name, _value):
            on_selected(name)

        self.dialog.pick_variable(allowed, on_selected, on_created)

    def _clear(self, _button):
        self._set_value("")

    def get(self):
        if self.expression:
            return self.expression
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
        self.rows = []

        self.attach_button = Gtk.Button(label="Attach…")
        self.attach_button.add_css_class("flat")
        self.attach_button.set_valign(Gtk.Align.CENTER)
        self.attach_button.set_tooltip_text(
            "Attach a variable holding a file or a folder")
        self.attach_button.connect("clicked", self._attach)
        self.row.add_suffix(self.attach_button)
        self._rebuild()
        self.row.set_expanded(True)

    def _rebuild(self):
        for child in self.rows:
            self.row.remove(child)
        self.rows = []
        if not self.names:
            empty = Adw.ActionRow(title="No files attached")
            empty.set_use_markup(False)
            empty.set_subtitle("Use Attach… to add a variable holding a file.")
            self.row.add_row(empty)
            self.rows.append(empty)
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
            self.row.add_row(row)
            self.rows.append(row)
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


class VariablesView(_View):
    """A list of project variables, chosen with the variable picker."""

    def __init__(self, dialog, param, value):
        super().__init__(dialog, param, value)
        from webstudio.project.subflows import parse_output_names

        if isinstance(value, str):
            text = value
        elif isinstance(value, (list, tuple)):
            text = "\n".join(str(item) for item in value)
        else:
            text = str(value or "")
        self.names = parse_output_names(text)

        self.row = Adw.ExpanderRow(title=param.label)
        self.row.set_use_markup(False)
        self.rows = []

        self.add_button = Gtk.Button(label="Add Variables…")
        self.add_button.set_icon_name("list-add-symbolic")
        self.add_button.add_css_class("flat")
        self.add_button.set_valign(Gtk.Align.CENTER)
        self.add_button.set_tooltip_text(
            "Choose one or more project variables")
        self.add_button.connect("clicked", self._add)
        self.row.add_suffix(self.add_button)
        self._rebuild()
        self.row.set_expanded(True)

    def _rebuild(self):
        for child in self.rows:
            self.row.remove(child)
        self.rows = []
        if not self.names:
            empty = Adw.ActionRow(title="No variables selected")
            empty.set_use_markup(False)
            empty.set_subtitle(
                "Use Add Variables…, or leave this empty to return every "
                "local variable.")
            self.row.add_row(empty)
            self.rows.append(empty)
        for name in self.names:
            row = Adw.ActionRow()
            row.set_use_markup(False)
            row.set_title(f"@{name}")
            remove = Gtk.Button(icon_name="user-trash-symbolic")
            remove.add_css_class("flat")
            remove.set_valign(Gtk.Align.CENTER)
            remove.set_tooltip_text("Remove this variable")
            remove.connect("clicked", lambda _b, n=name: self._remove(n))
            row.add_suffix(remove)
            self.row.add_row(row)
            self.rows.append(row)
        count = len(self.names)
        self.row.set_subtitle(
            f"Returns {count} variable{'s' if count != 1 else ''}"
            if count else "Returns every local variable")

    def _add(self, _button):
        def on_selected(name):
            clean = str(name or "").strip().lstrip("@")
            if clean and clean not in self.names:
                self.names.append(clean)
            self._rebuild()
            self._emit()

        self.dialog.pick_variable(
            None, on_selected, top_level_only=True, multiple=True)

    def _remove(self, name):
        if name in self.names:
            self.names.remove(name)
        self._rebuild()
        self._emit()

    def get(self):
        return "\n".join(self.names)


class SubflowArgumentsView(_View):
    """A parameter row per input of the selected subflow.

    The action still stores one ``name=value`` line per argument, so the
    runtime and the command engine see the same shape whether the dialog or a
    hand-written command line made it.
    """

    def __init__(self, dialog, param, value):
        super().__init__(dialog, param, value)
        self.row = Adw.ExpanderRow(title=param.label)
        self.row.set_use_markup(False)
        self.rows = []
        self.entries = {}
        self.subflow_view = None
        self.docs_rows = []
        self.docs_expander = Adw.ExpanderRow(
            title="Subflow documentation",
            subtitle="Description, inputs, outputs, and status")
        self.docs_expander.set_expanded(True)
        self._build_from(str(value or ""))
        self.row.set_expanded(True)

    def bind_subflow(self, view):
        self.subflow_view = view
        if view is not None:
            view.connect_changed(self._on_subflow_changed)
        self._build_from(self.get())

    def _on_subflow_changed(self):
        self._build_from(self.get())
        self._emit()

    def _current_subflow(self):
        from webstudio.project.subflows import (
            ensure_subflow_loaded, find_subflow,
        )

        if self.subflow_view is None:
            return None
        subflow = find_subflow(
            getattr(self.dialog.parent_window, "subflows", None) or [],
            self.subflow_view.get())
        return ensure_subflow_loaded(subflow)

    def _build_from(self, text):
        from webstudio.project.subflows import input_rows

        values = {}
        for line in str(text or "").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, _, value = line.partition("=")
            name = name.strip().lstrip("@")
            if name:
                values[name] = value.strip()

        for child in self.rows:
            self.row.remove(child)
        self.rows = []
        self.entries = {}
        for child in self.docs_rows:
            self.docs_expander.remove(child)
        self.docs_rows = []
        subflow = self._current_subflow()
        self._build_documentation(subflow)
        if subflow is None and self.subflow_view is not None \
                and str(self.subflow_view.get() or "").strip():
            missing = Adw.ActionRow(
                title="Subflow is missing",
                subtitle="Import this project file again in Settings → "
                         "Subflows. The saved input values are kept.")
            missing.add_css_class("missing-subflow")
            self.row.add_row(missing)
            self.rows.append(missing)

        known = set()
        for item in input_rows(subflow):
            name = item["name"]
            known.add(name)
            saved = values.get(name, "")
            shown = saved if saved != "" else self._default_text(item["value"])
            self._add_entry(name, shown, item["type"],
                            item.get("description", ""))
        for name, value in values.items():
            if name not in known:
                self._add_entry(name, value, "")
        if not self.entries:
            empty = Adw.ActionRow(title="No inputs")
            empty.set_subtitle(
                "Choose a subflow above to see its inputs."
                if subflow is None else "This subflow has no exposed inputs.")
            self.row.add_row(empty)
            self.rows.append(empty)

    def _add_docs_row(self, title, subtitle=""):
        row = Adw.ActionRow(title=title)
        row.set_use_markup(False)
        row.set_title_lines(0)
        if subtitle:
            row.set_subtitle(str(subtitle))
            row.set_subtitle_lines(0)
        self.docs_expander.add_row(row)
        self.docs_rows.append(row)
        return row

    def _build_documentation(self, subflow):
        from webstudio.project.subflows import (
            SUBFLOW_TAB_MODE_LABELS, SUBFLOW_TAB_SEPARATE,
            subflow_documentation,
        )

        if subflow is None:
            selected = (self.subflow_view is not None
                        and str(self.subflow_view.get() or "").strip())
            if selected:
                self.docs_expander.set_subtitle("Selected subflow is missing")
                self._add_docs_row(
                    "Subflow is missing",
                    "The saved input values are kept. Import this project "
                    "file again in Settings → Subflows.")
            else:
                self.docs_expander.set_subtitle("No subflow selected")
                self._add_docs_row(
                    "No subflow selected",
                    "Choose a subflow above to see its documentation.")
            return

        docs = subflow_documentation(subflow)
        if docs is None:
            self.docs_expander.set_subtitle("Documentation unavailable")
            self._add_docs_row(
                "Documentation unavailable",
                "The selected subflow could not be read.")
            return

        name = docs.get("name") or "Unnamed subflow"
        self.docs_expander.set_subtitle(
            f"{name} — {docs.get('action_count', 0)} action(s)")
        description = docs.get("description") or "No description provided."
        self._add_docs_row("Description", description)
        status = ("Protected (read-only)" if docs.get("protected")
                  else "Editable")
        self._add_docs_row("Status", status)
        call = docs.get("call") or {}
        tab_mode = str(call.get("tab_mode") or "")
        tab_label = SUBFLOW_TAB_MODE_LABELS.get(tab_mode, tab_mode)
        details = [tab_label] if tab_label else []
        if tab_mode == SUBFLOW_TAB_SEPARATE and call.get("tab_profile"):
            details.append(f"profile: {call['tab_profile']}")
        if details:
            self._add_docs_row("Call tab", " · ".join(details))
        self._add_docs_row(
            "Actions", f"{docs.get('action_count', 0)} action(s)")

        inputs = docs.get("inputs") or []
        if not inputs:
            self._add_docs_row("Inputs", "This subflow has no inputs.")
        for item in inputs:
            details = [str(item.get("type") or "text")]
            default = self._default_text(item.get("default"))
            details.append(f"default: {default}")
            description = str(item.get("description") or "").strip()
            if description:
                details.append(description)
            self._add_docs_row(
                f"Input: {item.get('name', '')}", " — ".join(details))

        outputs = docs.get("outputs") or []
        self._add_docs_row(
            "Outputs", ", ".join(str(item) for item in outputs)
            if outputs else "No explicit outputs.")

    @staticmethod
    def _default_text(value):
        if isinstance(value, (dict, list)):
            import json

            return json.dumps(value)
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    def _add_entry(self, name, value, type_name, description=""):
        row = Adw.EntryRow(title=name)
        row.set_text(str(value or ""))
        row.set_show_apply_button(False)
        details = []
        if type_name:
            details.append(type_name)
        if description:
            details.append(str(description))
        if details:
            row.set_tooltip_text(f"{name}: {' — '.join(details)}")
        row.connect("changed", lambda *_: self._emit())
        self.entries[name] = row
        self.row.add_row(row)
        self.rows.append(row)

    def get(self):
        # Keep every row, including one the user deliberately cleared: an
        # empty value is a real override for a text variable.  Values are
        # already prefilled with the subflow project's defaults, so this also
        # records the configuration the block will run with.
        return "\n".join(
            f"{name}={row.get_text().strip()}"
            for name, row in self.entries.items())
