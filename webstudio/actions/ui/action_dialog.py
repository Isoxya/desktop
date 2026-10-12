# -*- coding: utf-8 -*-
"""The schema-driven action editor dialog."""

import copy

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk

from webstudio.ui.key_handling import close_on_escape
from webstudio.app.session import command_target
from webstudio.app.scroll_anchor import capture_host_anchor, restore_host_anchor
from webstudio.command_engine.builders import action_command, action_with_settings
from webstudio.command_engine.engine import carry_out
from webstudio.command_engine.language import CommandError
from webstudio.actions.documentation import (
    documentation_entries, retry_documentation_entries,
)
from webstudio.actions.registry import get_spec, param_options
from webstudio.actions.spec import ActionSpec, ParamType
from webstudio.actions.ui.titles import action_title
from webstudio.actions.ui.dialog_special import (
    AssignmentView, ConditionView, ExpressionView, MathView,
)
from webstudio.actions.ui.dialog_views import (
    AttachmentsView, FieldsView, LOCATOR_VALUE_STRATEGIES, LocatorTextView,
    SECTION_HINTS, SelectView, SubflowArgumentsView, SwitchView,
    TextEntryView, TextView, VariableView, VariablesView,
)
from webstudio.ui.shell.errors import report_status_error


class ActionDialog(Adw.Window):
    """A schema-built form that saves by running a command."""

    def __init__(self, parent, action_item, is_new=False, target_list=None,
                 context=None, **_ignored):
        super().__init__(transient_for=parent, modal=True)
        close_on_escape(self)
        self.parent_window = parent
        self.action_item = (copy.deepcopy(action_item)
                            if isinstance(action_item, dict) else {})
        self.is_new = bool(is_new)
        self.target_list = (target_list if target_list is not None
                            else getattr(parent, "active_parent_list", None))
        self.command_context = dict(context or {})
        name = str(self.action_item.get("name") or "")
        self.spec = get_spec(name)
        if self.spec is None:
            self.spec = ActionSpec(
                name=name, group="", summary="This action is not in the catalog.")
        self.initial_action = action_with_settings(
            parent, self.action_item, {})
        self.params = self.spec.params_with_retry
        for param in self.params:
            if param.key not in self.initial_action:
                self.initial_action[param.key] = copy.deepcopy(param.default)

        self.views = {}
        self.option_views = []
        self._build_window()
        self._build_form()

    # -- the frame ---------------------------------------------------------- #
    def _build_window(self):
        """A GNOME dialog: Cancel and the main button live in the header bar.

        The action's readable name is the title and its category the subtitle;
        a warning or an error is a banner under the header, so it stays in
        view however far the form is scrolled.
        """
        self.set_default_size(580, -1)
        self.set_size_request(440, 240)
        title = action_title(self.spec.name)
        self.set_title(f"{'Add' if self.is_new else 'Edit'} {title}")

        self.toolbar = Adw.ToolbarView()
        self.set_content(self.toolbar)

        header = Adw.HeaderBar()
        header.set_show_start_title_buttons(False)
        header.set_show_end_title_buttons(False)
        self.window_title = Adw.WindowTitle(
            title=title, subtitle=self.spec.group or "")
        header.set_title_widget(self.window_title)

        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda _b: self.close())
        header.pack_start(cancel)

        self.save_button = Gtk.Button(
            label="Add" if self.is_new else "Apply")
        self.save_button.add_css_class("suggested-action")
        self.save_button.set_tooltip_text(
            "Add this action to the workflow (Ctrl+Enter)" if self.is_new
            else "Save the changes to this action (Ctrl+Enter)")
        self.save_button.connect("clicked", self.on_save_clicked)
        header.pack_end(self.save_button)
        self.set_default_widget(self.save_button)
        self.toolbar.add_top_bar(header)
        self._add_save_shortcut()

        self.documentation_expander = None
        if self.spec.danger:
            warning = Adw.Banner(
                title="This action can run code, delete data or spend money.")
            warning.set_button_label("Documentation")
            warning.connect(
                "button-clicked", lambda _b: self._show_documentation())
            warning.set_revealed(True)
            self.toolbar.add_top_bar(warning)

        self.error_banner = Adw.Banner()
        self.error_banner.add_css_class("action-dialog-error")
        self.error_banner.set_revealed(False)
        self.toolbar.add_top_bar(self.error_banner)

        self.scrolled = Gtk.ScrolledWindow()
        self.scrolled.set_vexpand(True)
        self.scrolled.set_max_content_height(650)
        self.scrolled.set_propagate_natural_height(True)
        self.toolbar.set_content(self.scrolled)

        clamp = Adw.Clamp(maximum_size=600, tightening_threshold=460)
        self.scrolled.set_child(clamp)
        self.content = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=30)
        self.content.set_margin_top(24)
        self.content.set_margin_bottom(32)
        self.content.set_margin_start(24)
        self.content.set_margin_end(24)
        clamp.set_child(self.content)

        self.content.append(self._build_description())

    def _add_save_shortcut(self):
        """Ctrl+Enter confirms, also while typing in a multi-line field."""
        trigger = Gtk.ShortcutTrigger.parse_string("<Control>Return")
        action = Gtk.CallbackAction.new(
            lambda *_args: (self.on_save_clicked(self.save_button), True)[1])
        controller = Gtk.ShortcutController()
        controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        controller.add_shortcut(Gtk.Shortcut.new(trigger, action))
        self.add_controller(controller)

    def _show_documentation(self):
        """Open the documentation section and bring it into view."""
        expander = self.documentation_expander
        if expander is None:
            return
        expander.set_expanded(True)
        expander.grab_focus()

    def _build_documentation(self):
        """The action's notes and every setting's help, collapsed by default."""
        expander = Adw.ExpanderRow()
        expander.set_title("Documentation")
        expander.set_expanded(False)

        def make_row(title, text):
            row = Adw.ActionRow(title=title)
            row.set_use_markup(False)
            row.set_title_lines(0)
            row.set_subtitle(text)
            row.set_subtitle_lines(0)
            row.set_activatable(False)
            row.add_css_class("action-dialog-documentation")
            return row

        for title, text in documentation_entries(self.spec):
            expander.add_row(make_row(title, text))

        # Retry help is long and only relevant for occasional failures.  Keep
        # it in its own nested section, collapsed even after Documentation is
        # opened, so the action's own settings stay easy to scan.
        retry_entries = retry_documentation_entries(self.spec)
        if retry_entries:
            retry = Adw.ExpanderRow()
            retry.set_title("Retry settings")
            retry.set_subtitle("Optional retry behavior and limits")
            retry.set_expanded(False)
            for title, text in retry_entries:
                retry.add_row(make_row(title, text))
            expander.add_row(retry)

        self.documentation_expander = expander
        return expander

    def _build_description(self):
        """What the action does, as plain text above its settings."""
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        card.add_css_class("action-dialog-description")
        summary = Gtk.Label(label=self.spec.summary)
        summary.set_wrap(True)
        summary.set_xalign(0.0)
        summary.add_css_class("dim-label")
        card.append(summary)
        return card

    def _build_form(self):
        # Build every view first.  A subflow's documentation belongs beside
        # its selection row, so the arguments view must exist before the row
        # order is decided.
        for param in self.params:
            self.views[param.key] = self._make_view(
                param, self.initial_action.get(param.key))

        arguments_view = self.views.get("arguments")
        bind = getattr(arguments_view, "bind_subflow", None)
        if callable(bind):
            bind(self.views.get("subflow"))

        groups = {}
        # Documentation and the optional retry settings are not what the user
        # came to change, so they share one quiet group at the bottom.
        extras = Adw.PreferencesGroup()
        retry_expander = None
        for param in self.params:
            view = self.views[param.key]
            section = param.section or "Settings"
            if section == "Retry":
                if retry_expander is None:
                    retry_expander = Adw.ExpanderRow()
                    retry_expander.set_title("Retry (optional)")
                    retry_expander.set_expanded(False)
                    retry_expander.set_tooltip_text(
                        "Automatically retry this action after a transient "
                        "failure. Off by default.")
                retry_expander.add_row(view.row)
                view.connect_changed(self._on_changed)
                continue
            if section not in groups:
                group = Adw.PreferencesGroup()
                if param.section:
                    group.set_title(section)
                hint = SECTION_HINTS.get(section)
                if hint:
                    group.set_description(hint)
                groups[section] = group
                self.content.append(group)
                if section == "AI":
                    self._add_ai_settings_button(group)
            groups[section].add(view.row)
            if param.key == "subflow":
                # The subflow documentation is filled in by the arguments
                # view, but belongs immediately under this selector.
                docs = getattr(arguments_view, "docs_expander", None)
                if docs is not None:
                    groups[section].add(docs)
            for extra in getattr(view, "extra_rows", ()):
                groups[section].add(extra)
            view.connect_changed(self._on_changed)

        extras.add(self._build_documentation())
        if retry_expander is not None:
            extras.add(retry_expander)

        if not self.params:
            group = Adw.PreferencesGroup()
            row = Adw.ActionRow(title="No configuration needed")
            row.set_subtitle(self.spec.summary)
            group.add(row)
            self.content.append(group)

        self.content.append(extras)

        self._refresh_visibility()

    # -- the rows ----------------------------------------------------------- #
    def _make_view(self, param, value):
        if param.widget == "math":
            return MathView(self, param, value)
        if param.widget == "assignment":
            return AssignmentView(self, param, value)
        if param.widget == "expression":
            return ExpressionView(self, param, value)
        if param.widget == "condition":
            return ConditionView(self, param, value)
        if param.widget == "subflow_arguments":
            return SubflowArgumentsView(self, param, value)
        if param.widget == "variables":
            return VariablesView(self, param, value)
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
        if param.type is ParamType.TEXT and param.key in LOCATOR_VALUE_STRATEGIES:
            return LocatorTextView(self, param, value)
        return TextEntryView(self, param, value)

    def option_pairs(self, param, value):
        """The values and readable labels of a fixed list."""
        current = "" if value is None else str(value)

        if param.options_from == "subflows":
            subflows = getattr(self.parent_window, "subflows", None) or []
            values = []
            labels = []
            for subflow in subflows:
                name = str(subflow.get("name") or "").strip()
                if not name or name in values:
                    continue
                values.append(name)
                labels.append(f"{name} ({subflow.get('id') or 'subflow'})")
            if current and current not in values:
                values.insert(0, current)
                labels.insert(0, current)
            if not values:
                return [""], ["No subflows yet"]
            return values, labels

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
        for param in self.params:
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
        self.error_banner.set_revealed(False)
        self._refresh_visibility()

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
        for param in self.params:
            view = self.views.get(param.key)
            action[param.key] = (
                view.get() if view is not None
                else self.initial_action.get(param.key, param.default))
        return action

    def command_line(self):
        """The command line the form currently describes."""
        return action_command(
            self.collect_action(), is_new=self.is_new)

    def _show_error(self, message):
        report_status_error(self.parent_window, message)
        self.error_banner.set_title(message)
        self.error_banner.set_revealed(True)

    def on_save_clicked(self, _button):
        """Run the command the form describes; the engine owns the change."""
        self.error_banner.set_revealed(False)
        # Adding an action changes the list height.  Prefer the anchor taken
        # when the row menu was pressed; fall back to the current viewport for
        # dialogs opened in another way.  Either way the list is returned to
        # the same place once the new row exists.
        scroll_anchor = None
        if self.is_new:
            scroll_anchor = getattr(
                self.parent_window, "_pending_add_scroll_anchor", None)
            if scroll_anchor is None:
                scroll_anchor = capture_host_anchor(self.parent_window)
        try:
            line = self.command_line()
            context = dict(self.command_context)
            if self.is_new:
                context["target_list"] = self.target_list
                insert_index = getattr(
                    self.parent_window, "active_insert_index", None)
                if insert_index is not None:
                    context["insert_index"] = insert_index
            message = carry_out(
                command_target(self.parent_window), line, context=context)
        except CommandError as exc:
            self._show_error(str(exc))
            return

        changed = context.get("added_action") or context.get("edited_action")
        added = context.get("added_action")
        hook = getattr(self.parent_window, "action_added_hook", None)
        if added is not None and callable(hook):
            self.parent_window.action_added_hook = None
            try:
                hook(added)
            except Exception:
                pass
        if changed is not None:
            try:
                self.parent_window.flash_action = changed
                refresh = getattr(
                    self.parent_window, "refresh_action_row", None)
                if callable(refresh):
                    refresh(changed)
                else:
                    self.parent_window.rebuild_list_box()
            except Exception:
                pass
        if self.is_new:
            self.parent_window._pending_add_scroll_anchor = None
        restore_host_anchor(self.parent_window, scroll_anchor)
        if message and hasattr(self.parent_window, "command_said"):
            self.parent_window.command_said(message)
        self.close()

    # -- picking a variable ------------------------------------------------- #
    def pick_variable(self, allowed_types, on_selected, on_created=None,
                      top_level_only=False, multiple=False):
        """Open the project's variable picker.

        The picker lives with the editor it grew up in; it is imported here
        so the builder itself stays a plain renderer of the schema.
        """
        from webstudio.actions.ui.variable_selector import VariableSelectorPopup

        popup = VariableSelectorPopup(
            parent_edit_dialog=self,
            allowed_types=allowed_types,
            on_variable_selected=on_selected,
            on_variable_created=on_created or (lambda _name, _value: None),
            top_level_only=top_level_only,
            multiple=multiple,
        )
        popup.present()
