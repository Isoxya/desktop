# -*- coding: utf-8 -*-
r"""The command palette.

A panel that lies over the window: a field to write in and the list of the
commands that can be written.  A command is a line of text, and every
command the editor can do by hand can be done here by writing it::

    actions\add\<Action>\<setting>=<value>

The palette is closed by its own button, by the escape key, and by a click
anywhere away from it.
"""
import copy

from gi.repository import Gtk, Gdk, GLib, Adw, Pango

from webstudio import command_handlers
from webstudio import commands as command_module
from webstudio import variables as variable_module
from webstudio.actions.catalog import (
    ACTION_SPECS, ParamType, get_spec, param_options,
)


class CommandPaletteMixin:
    """Builds and drives the command palette."""

    def setup_command_palette(self, overlay):
        """Put the palette, and the sheet that closes it, over the window."""
        # The sheet lies over everything and takes the clicks that are not
        # meant for the palette: they close it.
        sheet = Gtk.Box()
        sheet.add_css_class("command-sheet")
        sheet.set_visible(False)
        click = Gtk.GestureClick()
        click.connect("pressed", self.on_command_sheet_clicked)
        sheet.add_controller(click)
        overlay.add_overlay(sheet)
        self.command_sheet = sheet
        self.command_sheet_click = click

        self.command_palette = self.build_command_palette()
        self.command_palette.set_visible(False)
        overlay.add_overlay(self.command_palette)

    def build_command_palette(self):
        """Build the panel that lies over the window."""
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        panel.add_css_class("command-palette")
        panel.set_valign(Gtk.Align.START)
        panel.set_halign(Gtk.Align.CENTER)
        panel.set_margin_top(48)
        panel.set_margin_start(12)
        panel.set_margin_end(12)
        panel.set_size_request(460, -1)

        # The field, with the magnifying glass at the start and the way out
        # at the end, both of them inside the field.
        self.command_entry = Gtk.Entry()
        self.command_entry.set_placeholder_text("Search commands…")
        self.command_entry.set_hexpand(True)
        self.command_entry.set_icon_from_icon_name(
            Gtk.EntryIconPosition.PRIMARY, "system-search-symbolic")
        self.command_close_icon = "window-close-symbolic"
        self.command_entry.set_icon_from_icon_name(
            Gtk.EntryIconPosition.SECONDARY, self.command_close_icon)
        self.command_entry.connect("icon-press",
                                   self.on_command_palette_icon_press)
        self.command_entry.connect("changed",
                                   self.on_command_palette_search)
        self.command_entry.connect("activate",
                                   self.on_command_palette_activate)

        # Escape takes the palette away again.
        keys = Gtk.EventControllerKey.new()
        keys.connect("key-pressed", self.on_command_palette_key_pressed)
        self.command_entry.add_controller(keys)

        # The field takes the cursor as soon as the palette is on screen.
        panel.connect("map", lambda *_: self._focus_command_entry())
        panel.append(self.command_entry)

        self.command_list = Gtk.ListBox()
        # The rows are picked, so the list lets one be chosen.
        self.command_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.command_list.add_css_class("command-list")

        # The list is as tall as it needs to be, up to a handful of rows,
        # and then it scrolls.
        list_scrolled = Gtk.ScrolledWindow()
        list_scrolled.set_child(self.command_list)
        list_scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        list_scrolled.set_propagate_natural_height(True)
        list_scrolled.set_max_content_height(320)
        panel.append(list_scrolled)

        self.command_note = Gtk.Label(label="")
        self.command_note.set_xalign(0.0)
        self.command_note.add_css_class("command-note")
        panel.append(self.command_note)

        return panel

    # -- opening and closing ------------------------------------------------- #
    def open_command_palette(self):
        """Show the palette and put the cursor in the field."""
        palette = getattr(self, "command_palette", None)
        if palette is None:
            return
        palette.set_visible(True)
        sheet = getattr(self, "command_sheet", None)
        if sheet is not None:
            sheet.set_visible(True)
        self.command_entry.set_text("")
        self.on_command_palette_search(self.command_entry)
        # The panel has to be on the screen before it can hold the cursor.
        self._focus_command_entry()
        GLib.idle_add(self._focus_command_entry)

    def close_command_palette(self):
        """Take the palette away again."""
        palette = getattr(self, "command_palette", None)
        if palette is not None:
            palette.set_visible(False)
        sheet = getattr(self, "command_sheet", None)
        if sheet is not None:
            sheet.set_visible(False)

    def toggle_command_palette(self):
        """Show the palette, or take it away again."""
        palette = getattr(self, "command_palette", None)
        if palette is None:
            return
        if palette.get_visible():
            self.close_command_palette()
        else:
            self.open_command_palette()

    def on_command_palette_icon_press(self, entry, icon_pos):
        """The cross in the field closes the palette."""
        if icon_pos == Gtk.EntryIconPosition.SECONDARY:
            self.close_command_palette()
            return True
        return False

    def on_command_sheet_clicked(self, gesture, n_press, x, y):
        """A click away from the palette closes it."""
        self.close_command_palette()

    # -- what is written ----------------------------------------------------- #
    def on_command_palette_search(self, entry):
        """Show what can be written at this point of the command line."""
        written = entry.get_text().strip()
        path, looking = self._command_path(written)
        entries = self._visible_entries(
            self._command_entries(path, written_text=entry.get_text(),
                                  looking=looking),
            looking)

        while child := self.command_list.get_first_child():
            self.command_list.remove(child)

        # A line that can be run is offered first.
        runnable = self._command_that_can_run(written)
        if runnable is not None:
            self.command_list.append(self._build_run_row(written))

        shown = 0
        for label, detail, insert in entries:
            self.command_list.append(self._build_entry_row(label, detail, insert))
            shown += 1

        if runnable is None and not shown:
            self.command_note.set_visible(True)
            if written:
                self.command_note.set_text(f"Nothing matches \"{written}\".")
            else:
                self.command_note.set_text(
                    "Write a command, or pick one from the list.")
        else:
            self.command_note.set_visible(False)
        return False

    def _command_path(self, text):
        """How far into the command line the writing has come.

        Everything before the piece being typed is committed; the last piece
        narrows what is shown.  A line that ends with the separator is
        between pieces.
        """
        committed, current = self._line_arguments(text)
        path = [argument["raw"] for argument in committed]
        return path, "" if current is None else current["raw"]

    @staticmethod
    def _visible_entries(entries, looking):
        """The entries that fit what is being typed.

        A value that follows "key=" is already narrowed by the step that
        gave it, so only plain words are narrowed here.
        """
        looking = str(looking or "")
        if not looking:
            return list(entries)
        needle = looking.lower()
        visible = []
        for label, detail, insert in entries:
            if "=" not in looking and "=" not in str(insert):
                if (needle not in str(label).lower()
                        and needle not in str(detail).lower()):
                    continue
            visible.append((label, detail, insert))
        return visible

    # -- reading a line ------------------------------------------------------ #
    @staticmethod
    def _argument(argument):
        """One argument of a command line, as a name, a value and its text."""
        escape = command_module.escape_piece
        if isinstance(argument, tuple):
            key, value = argument
            return {"key": key, "value": value,
                    "raw": f"{key}={escape(value)}"}
        return {"key": None, "value": argument, "raw": escape(argument)}

    def _line_arguments(self, text):
        """Split a command line into committed arguments and the one typed.

        The reading itself is the command language's, so the palette and the
        commands always agree on where one argument ends.
        """
        committed, current = command_module.split_line(text)
        return ([self._argument(argument) for argument in committed],
                None if current is None else self._argument(current))

    # -- what can be written next -------------------------------------------- #
    def _command_entries(self, path, written_text="", looking=""):
        """What can be written at this place in the command line.

        Each entry is a name, what it means, and the text that is written
        when it is picked.
        """
        if not path:
            return [(info["id"], info["summary"],
                     info["id"] + command_module.SEPARATOR)
                    for info in command_module.KIND_INFO]

        kind = command_module.KINDS.get(path[0], path[0])
        if kind not in command_module.KINDS.values():
            return []

        if len(path) == 1:
            return [(command["id"].split("/", 1)[1], command["summary"],
                     command["id"].split("/", 1)[1]
                     + command_module.SEPARATOR)
                    for command in command_module.COMMANDS
                    if command["id"].startswith(f"{kind}/")]

        command = command_module.find_command(
            f"{kind}/{str(path[1]).strip().lower()}")
        if command is None:
            return []
        return self._command_completions(command, written_text)

    def _command_completions(self, command, written_text):
        """The next pieces of a command, taken from its steps."""
        steps = command_module.command_steps(command)
        committed, current = command_module.split_line(written_text)
        index, provided = command_module.advance(steps, committed[2:])
        if index >= len(steps):
            return []

        step = steps[index]
        more = index + 1 < len(steps)

        if isinstance(current, tuple):
            return self._value_completions(
                step, provided, current[0], current[1], more)

        typing = "" if current is None else str(current)
        return self._step_completions(step, provided, typing, more)

    def _step_completions(self, step, provided, typing, more):
        """What can follow for one step of a command."""
        source = str(step.get("source") or "")

        if source == "action_name":
            return self._action_name_entries(typing, more)

        if source == "action_ref":
            return self._action_choice_entries(typing, insert_separator=more)

        if source == "action_block_ref":
            return self._action_choice_entries(
                typing, only=self._is_block, insert_separator=more)

        if source == "action_placement":
            if any(key in provided
                   for key in command_module.ACTION_PLACEMENT_KEYS):
                return []
            return self._placement_key_entries(typing)

        if source in ("variable_ref", "variable_dict_ref",
                      "variable_container_ref"):
            exclude_key = str(step.get("exclude_from") or "")
            return self._variable_choice_entries(
                typing, only_dict=source == "variable_dict_ref",
                only_containers=source == "variable_container_ref",
                insert_separator=more,
                exclude=provided.get(exclude_key, "") if exclude_key else "")

        if source == "variable_new":
            return self._free_step_entries(step)

        if source == "whole_number":
            return self._free_step_entries(step)

        if source == "action_parameters":
            return self._param_key_entries(
                provided.get(str(step.get("subject_from") or ""), ""),
                provided, typing,
                allow_placement=bool(step.get("allow_placement")))

        if source == "project_setting":
            return self._project_setting_key_entries(typing)

        if source in ("choice", "value"):
            options = command_module.options_for(step, provided)
            if options:
                return self._option_entries(step, options, typing, more)
            if source == "value":
                return self._free_step_entries(step)

        # A value written by hand: there is nothing to suggest.
        return []

    def _value_completions(self, step, provided, key, value, more):
        """What a "key=value" piece can hold."""
        key = str(key)
        value = str(value)
        source = str(step.get("source") or "")

        if source == "action_placement":
            if key in command_module.ACTION_PLACEMENT_KEYS:
                only = self._is_block if key == "parent" else None
                return self._action_choice_entries(
                    value, only=only, insert_separator=more)
            return []

        if source == "action_parameters":
            name, _action = self._resolve_action(
                provided.get(str(step.get("subject_from") or ""), ""))
            spec = get_spec(name)
            param = spec.param(key) if spec is not None else None
            if param is None:
                if (step.get("allow_placement")
                        and key in command_module.ACTION_PLACEMENT_KEYS):
                    only = self._is_block if key == "parent" else None
                    return self._action_choice_entries(
                        value, only=only, insert_separator=True)
                return []
            return self._param_value_entries(param, value)

        if source == "project_setting":
            return self._project_setting_value_entries(
                provided, key, value, more)

        if str(step.get("insert") or "") and str(step.get("key")) == key:
            options = command_module.options_for(step, provided)
            return self._option_entries(step, options, value, more)
        return []

    @staticmethod
    def _option_entries(step, options, typing, more):
        """The fixed words a step takes, as entries."""
        key = step.get("key")
        needle = str(typing or "").lower()
        separator = command_module.SEPARATOR if more else ""
        return [(str(option), f"{step.get('label', key)}: {option}",
                 f"{key}={command_module.escape_piece(option)}{separator}")
                for option in options
                if needle in str(option).lower()]

    @staticmethod
    def _free_step_entries(step):
        """The one row that says a value is typed by hand."""
        insert = str(step.get("insert") or "")
        if not insert:
            return []
        return [(insert, f"{step.get('label', 'Value')} — type a value.",
                 insert)]

    def _action_name_entries(self, typing, more=True):
        """Every action the catalog knows, narrowed by what is typed."""
        needle = str(typing or "").strip().lower()
        entries = []
        for spec in ACTION_SPECS:
            if needle and needle not in spec.name.lower():
                continue
            detail = spec.summary
            if spec.is_block:
                detail = f"Block · {detail}"
            if spec.danger:
                detail = f"Runs code · {detail}"
            insert = spec.name + (
                command_module.SEPARATOR if more else "")
            entries.append((spec.name, detail, insert))
        return entries

    def _resolve_action(self, reference):
        """The action a reference names, by its id or by its action name."""
        reference = str(reference or "")
        action = self._action_by_id(reference) if reference else None
        if action is not None:
            return str(action.get("name", "")), action
        return command_module.canonical_action_name(reference), None

    def _placement_key_entries(self, typing=""):
        """The places a pasted action can go."""
        needle = str(typing or "").strip().lower()
        entries = []
        for key in command_module.ACTION_PLACEMENT_KEYS:
            label = command_module.PLACEMENT_LABELS[key]
            if needle and needle not in key and needle not in label.lower():
                continue
            entries.append((f"{key}=", label, f"{key}="))
        return entries

    def _param_key_entries(self, reference, provided, typing="",
                           allow_placement=False):
        """The settings the chosen action takes, from its schema."""
        name, action = self._resolve_action(reference)
        spec = get_spec(name)
        if spec is None:
            return []
        needle = str(typing or "").strip().lower()
        entries = []
        for param in spec.params:
            if needle and needle not in param.key.lower() \
                    and needle not in param.label.lower():
                continue
            current = provided.get(param.key)
            if current in (None, "") and action is not None:
                current = action.get(param.key)
            if current in (None, "") and action is None:
                # A new action will take what the project chooses.
                current = self._project_value(param)
            detail = param.label
            if current not in (None, ""):
                detail += f" (now: {current})"
            if param.required:
                detail += " · required"
            if param.help:
                detail += f" — {param.help}"
            entries.append((f"{param.key}=", detail, f"{param.key}="))

        if (allow_placement
                and not any(key in provided
                            for key in command_module.ACTION_PLACEMENT_KEYS)):
            for key in command_module.ACTION_PLACEMENT_KEYS:
                label = command_module.PLACEMENT_LABELS[key]
                if needle and needle not in key and needle not in label.lower():
                    continue
                entries.append((f"{key}=", label, f"{key}="))
        return entries

    def _project_value(self, param):
        """The value a project gives a setting, when it follows one."""
        key = str(getattr(param, "project_default", "") or "")
        config = getattr(self, "webdriver_config", None)
        if not key or not isinstance(config, dict):
            return ""
        return str(config.get(key) or "")

    def _selectable_browsers(self):
        from webstudio.browser import profiles as browser_profiles
        return browser_profiles.selectable_browsers()

    def _current_browser(self, choices=None):
        """The installed browser record matching the project configuration."""
        choices = choices if choices is not None else self._selectable_browsers()
        config = getattr(self, "webdriver_config", None)
        if not isinstance(config, dict):
            return None
        name = config.get("browser")
        b_type = config.get("browser_type")
        app_id = config.get("browser_app_id")
        for browser in choices:
            if (browser.get("name") == name
                    and browser.get("type") == b_type
                    and browser.get("app_id") == app_id):
                return browser
        for browser in choices:
            if (browser.get("name") == name
                    and browser.get("type") == b_type):
                return browser
        return None

    @staticmethod
    def _browser_named(text, choices):
        """The one browser a label or short name identifies."""
        needle = str(text or "").strip().lower()
        if not needle:
            return None
        labels = [item for item in choices
                  if str(item.get("label", "")).lower() == needle]
        if len(labels) == 1:
            return labels[0]
        names = [item for item in choices
                 if str(item.get("name", "")).lower() == needle]
        return names[0] if len(names) == 1 else None

    def _profile_token(self, provided, choices=None):
        from webstudio.browser import profiles as browser_profiles
        choices = choices if choices is not None else self._selectable_browsers()
        chosen = str(provided.get("browser") or "").strip()
        browser = (self._browser_named(chosen, choices) if chosen
                   else self._current_browser(choices))
        if browser is not None:
            return browser_profiles.browser_token(
                browser.get("name"), browser.get("type"))
        config = getattr(self, "webdriver_config", None)
        if not isinstance(config, dict):
            return browser_profiles.BUILTIN_TOKEN
        return browser_profiles.browser_token(
            config.get("browser"), config.get("browser_type"))

    def _current_project_setting(self, key, choices=None):
        config = getattr(self, "webdriver_config", None)
        if not isinstance(config, dict):
            config = {}
        if key == "project_name":
            getter = getattr(self, "project_name", None)
            return str(getter() or "") if callable(getter) else ""
        if key == "browser":
            browser = self._current_browser(choices)
            return (str(browser.get("label") or "") if browser
                    else str(config.get("browser") or ""))
        if key == "profile":
            token = self._profile_token({}, choices)
            from webstudio.browser import profiles as browser_profiles
            profile_key = ("builtin_profile"
                           if token == browser_profiles.BUILTIN_TOKEN
                           else "profile")
            return str(config.get(profile_key)
                       or browser_profiles.DEFAULT_PROFILE)
        if key == "lock":
            checker = getattr(self, "edits_locked", None)
            locked = (bool(checker()) if callable(checker)
                      else bool(getattr(self, "project_locked", False)))
            return "true" if locked else "false"
        if key == "verbose_logging":
            return "true" if config.get("verbose_logging", False) else "false"
        if key == "default_selector":
            return str(config.get("default_selector")
                       or command_module.DEFAULT_SELECTORS[0])
        return ""

    def _project_setting_key_entries(self, typing):
        """The project settings a ``settings\\set`` line can change."""
        needle = str(typing or "").strip().lower()
        labels = command_module.PROJECT_SETTING_LABELS
        keys = [key for key in command_module.PROJECT_SETTING_KEYS
                if not needle or needle in key.lower()
                or needle in labels.get(key, key).lower()]
        choices = (self._selectable_browsers()
                   if any(key in ("browser", "profile") for key in keys)
                   else None)
        entries = []
        for key in keys:
            label = command_module.PROJECT_SETTING_LABELS.get(key, key)
            current = self._current_project_setting(key, choices)
            detail = label
            if current:
                detail += f" (now: {current})"
            entries.append((f"{key}=", detail, f"{key}="))
        return entries

    def _project_setting_value_entries(self, provided, key, value, more):
        """The values one project setting accepts."""
        needle = str(value or "").strip().lower()
        separator = command_module.SEPARATOR
        key = str(key)

        def entry(option, detail):
            return (str(option), detail,
                    f"{key}={command_module.escape_piece(str(option))}"
                    f"{separator}")

        if key == "project_name":
            return []

        if key == "browser":
            choices = self._selectable_browsers()
            current = self._current_browser(choices)
            entries = []
            for browser in choices:
                label = str(browser.get("label") or "")
                if needle and needle not in label.lower():
                    continue
                detail = f"Browser: {label}"
                if browser is current:
                    detail += " · now"
                entries.append(entry(label, detail))
            return entries

        if key == "profile":
            from webstudio.browser import profiles as browser_profiles
            token = self._profile_token(provided)
            names = [record["name"]
                     for record in browser_profiles.list_library_profiles(token)]
            if browser_profiles.DEFAULT_PROFILE not in names:
                names.insert(0, browser_profiles.DEFAULT_PROFILE)
            config = getattr(self, "webdriver_config", None)
            if not isinstance(config, dict):
                config = {}
            profile_key = ("builtin_profile"
                           if token == browser_profiles.BUILTIN_TOKEN
                           else "profile")
            current = str(config.get(profile_key)
                          or browser_profiles.DEFAULT_PROFILE)
            entries = []
            for name in names:
                if needle and needle not in name.lower():
                    continue
                detail = f"Profile: {name}"
                if name == current:
                    detail += " · now"
                entries.append(entry(name, detail))
            return entries

        if key == "lock":
            current = self._current_project_setting(key)
            return [entry(option,
                          f"Lock editing: {option}"
                          + (" · now" if option == current else ""))
                    for option in ("true", "false")
                    if needle in option]

        if key == "verbose_logging":
            current = self._current_project_setting(key)
            return [entry(option,
                          f"Verbose logging: {option}"
                          + (" · now" if option == current else ""))
                    for option in ("true", "false")
                    if needle in option]

        if key == "default_selector":
            current = self._current_project_setting(key)
            return [entry(option,
                          f"Default selector: {option}"
                          + (" · now" if option == current else ""))
                    for option in command_module.DEFAULT_SELECTORS
                    if needle in option.lower()]

        return []

    def _param_value_entries(self, param, typing):
        """The values a setting accepts, taken from its schema."""
        needle = str(typing or "").strip()
        options = [str(option) for option in param_options(param)]
        if options:
            chosen = self._project_value(param)
            if chosen in options:
                # What the project uses is the one most likely wanted.
                options = [chosen] + [option for option in options
                                      if option != chosen]
            return [(option,
                     f"{param.label}: {option}"
                     + (" · project default" if option == chosen else ""),
                     f"{param.key}="
                     f"{command_module.escape_piece(option)}"
                     f"{command_module.SEPARATOR}")
                    for option in options
                    if needle.lower() in option.lower()]

        if param.type is ParamType.BOOLEAN:
            return [(value, f"{param.label}: {value}",
                     f"{param.key}={value}{command_module.SEPARATOR}")
                    for value in variable_module.value_choices_for(
                        param.type.value)
                    if needle.lower() in value]

        if param.type in (ParamType.VARIABLE, ParamType.FILE_LIST):
            accepts = param.accepts
            if param.type is ParamType.FILE_LIST and not accepts:
                accepts = (str,)
            entries = []
            for name, value in self._variable_candidates(accepts):
                if needle.lower().lstrip("@") not in name.lower():
                    continue
                reference = param.ref_prefix + name
                entries.append(
                    (reference,
                     f"{param.label}: {variable_module.describe(value)}",
                     f"{param.key}="
                     f"{command_module.escape_piece(reference)}"
                     f"{command_module.SEPARATOR}"))
            return entries

        return [(f"{param.key}=",
                 f"{param.label} — type a value, or @variable.",
                 f"{param.key}=")]

    # -- the things a command can name --------------------------------------- #
    def _is_block(self, action):
        """Whether an action holds other actions."""
        return command_module.is_block_action(action)

    def _action_by_id(self, reference):
        try:
            return command_module.action_path(self.actions, reference)[1]
        except command_module.CommandError:
            return None

    def _action_choice_entries(self, typing="", only=None,
                               insert_separator=False):
        """The actions of the workflow as palette entries, keyed by id."""
        needle = typing.strip().lstrip("#@").lower()
        entries = []
        for action, parent, depth in command_module.walk_actions(self.actions):
            if only is not None and not only(action):
                continue
            action_id = str(action.get("id") or "")
            name = str(action.get("name", ""))
            if not action_id:
                continue
            if needle and not (action_id.lower().startswith(needle)
                               or needle in name.lower()):
                continue
            spec = get_spec(name)
            first = ""
            if spec is not None and spec.params:
                first = action.get(spec.params[0].key, "")
            detail = "    " * depth + (
                "▾ " if self._is_block(action) else "") + name
            if first not in (None, ""):
                detail += f" — {variable_module.describe(first)}"
            if parent is not None:
                detail += f"  (inside {parent.get('id', '?')})"
            insert = action_id + (
                command_module.SEPARATOR if insert_separator else "")
            entries.append((action_id, detail, insert))
        return entries

    def _variable_choice_entries(self, typing="", only_dict=False,
                                 only_containers=False, insert_separator=False,
                                 exclude=""):
        """The variables of the project, keyed by their path."""
        needle = str(typing or "").strip().lstrip("@").lower()
        excluded = str(exclude or "").strip()
        accepts = ((dict,) if only_dict else
                   ((dict, list) if only_containers else ()))
        entries = []
        for name, value in self._variable_candidates(accepts):
            if excluded and (name == excluded
                             or name.startswith(excluded + ".")
                             or name.startswith(excluded + "[")):
                continue
            if needle and needle not in name.lower():
                continue
            insert = command_module.escape_piece(name) + (
                command_module.SEPARATOR if insert_separator else "")
            entries.append((name, variable_module.describe(value), insert))
        return entries

    def _variable_candidates(self, accepts=()):
        """Every variable, including the ones inside dictionaries."""
        found = list(variable_module.walk(self.variables))
        if accepts:
            found = [(name, value) for name, value in found
                     if isinstance(value, accepts)]
        return found

    def on_command_palette_activate(self, entry):
        """Run what has been written."""
        written = entry.get_text().strip()
        if not written:
            return
        if self.run_command(written):
            self.close_command_palette()

    def on_command_palette_key_pressed(self, controller, keyval, keycode, state):
        """Escape leaves the palette."""
        if keyval == Gdk.KEY_Escape:
            self.close_command_palette()
            return True
        return False

    def _command_that_can_run(self, written):
        """The command a line asks for, when the line says enough of it."""
        if not written:
            return None
        try:
            command, tail = command_module.parse_command(written)
        except command_module.CommandError:
            return None
        if not self._command_is_complete(command, tail):
            return None
        return command

    def _command_is_complete(self, command, tail):
        """Whether a command line says everything the command needs."""
        return command_module.is_complete(command, tail, self)

    def _build_run_row(self, written):
        """The row that runs what has been written."""
        row = Gtk.ListBoxRow()
        row.set_selectable(False)
        # Running is not a piece to write: the click carries the line out
        # itself, so the row does not take part in the list's selection.
        row.set_activatable(False)
        row.add_css_class("command-row")
        row.add_css_class("command-row-run")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title = Gtk.Label(label=f"Run: {written}")
        title.set_xalign(0.0)
        title.add_css_class("command-syntax")
        box.append(title)

        note = Gtk.Label(label="Press Enter or click to carry this out.")
        note.set_xalign(0.0)
        note.add_css_class("command-note")
        box.append(note)

        row.set_child(box)
        row.set_cursor_from_name("pointer")
        row.set_tooltip_text("Click to run this command.")

        click = Gtk.GestureClick()
        click.set_button(Gdk.BUTTON_PRIMARY)
        click.connect("pressed", self.on_command_run_row_pressed, written)
        row.add_controller(click)
        return row

    def _build_entry_row(self, label, detail, insert):
        """One thing that can be written."""
        row = Gtk.ListBoxRow()
        row.set_activatable(True)
        row.add_css_class("command-row")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title = Gtk.Label(label=str(label))
        title.set_xalign(0.0)
        title.add_css_class("heading")
        box.append(title)

        if detail:
            note = Gtk.Label(label=str(detail))
            note.set_xalign(0.0)
            note.add_css_class("command-note")
            note.set_ellipsize(Pango.EllipsizeMode.END)
            box.append(note)

        row.set_child(box)

        # Picking a thing writes it into the line, so that it can be
        # finished by hand.  The press is caught here, and the row is
        # activatable as well, so that the keyboard does the same.
        click = Gtk.GestureClick()
        click.connect("pressed", self.on_command_row_pressed, str(label),
                      str(insert))
        row.add_controller(click)
        row.connect("activate", self.on_command_row_activated, str(label),
                    str(insert))
        return row

    def on_command_row_pressed(self, gesture, n_press, x, y, label, insert):
        """A thing that is picked writes itself into the line."""
        self._write_command_piece(label, insert)

    def on_command_run_row_pressed(self, gesture, n_press, x, y, written):
        """A click on the row that offers to run the line carries it out."""
        if not written:
            return
        if self.run_command(written):
            self.close_command_palette()

    def on_command_row_activated(self, row, label, insert):
        """A thing that is picked writes itself into the line."""
        self._write_command_piece(label, insert)

    def _write_command_piece(self, label, insert):
        """Put a piece of the command line into the field.

        The piece being typed is replaced; when the line is between pieces,
        the new one is appended.  Picking the same thing twice (the row fires
        both a press and an activate) changes nothing.
        """
        insert = str(insert or "")
        if not insert:
            return

        line = self.command_entry.get_text().strip()
        separator = command_module.SEPARATOR
        if line and (line == insert
                     or line.endswith(separator + insert)
                     or line.endswith(insert)):
            return

        if not line:
            new_line = insert
        else:
            # Replace the argument being typed, not the last piece after a
            # separator: a value may hold separators of its own.
            committed, current = self._line_arguments(line)
            prefix = separator.join(argument["raw"]
                                    for argument in committed)
            piece = insert
            typed = (command_module.without_trailing_separator(insert))
            if current is not None and current["raw"] in (insert, typed):
                # What was typed is already this: only the separator in
                # front of the next piece is still missing.
                piece = current["raw"] + (
                    separator
                    if command_module.ends_with_separator(insert) else "")
            new_line = (prefix + separator if prefix else "") + piece

        if new_line == line:
            return
        self.command_entry.set_text(new_line)
        # Setting the text and taking the cursor back can select the whole
        # line, so typing would replace the command that was just built.
        # Put the cursor at the end and leave nothing selected.
        self.command_entry.grab_focus_without_selecting()
        self.command_entry.set_position(-1)
        self.command_entry.select_region(-1, -1)

    # -- carrying a command out ---------------------------------------------- #
    def run_command(self, text):
        """Carry out a command line.

        Returns True when the command was carried out.
        """
        try:
            message = command_handlers.carry_out(self, text)
        except command_module.CommandError as exc:
            self.command_failed(str(exc))
            return False

        if message:
            self.command_said(message)
        return True

    # -- what a command shows ------------------------------------------------ #
    def command_changed(self, variables=False):
        """Show what has changed on the screen and write it down."""
        self.rebuild_list_box()
        if self.actions and self.main_stack.get_visible_child_name() != "list":
            # The workflow is what the command was about: show it.
            self.main_stack.set_visible_child_name("list")
        if variables:
            self.rebuild_var_list(animate=True)
            self.runtime_variables = copy.deepcopy(self.variables)
        self.save_app_state()

    def command_said(self, message):
        """Tell the user what has been done."""
        toast = Adw.Toast.new(message)
        self.toast_overlay.add_toast(toast)

    def command_failed(self, message):
        """Tell the user that the command could not be carried out."""
        self.command_note.set_visible(True)
        self.command_note.set_text(message)
        toast = Adw.Toast.new(message)
        self.toast_overlay.add_toast(toast)

    def _focus_command_entry(self):
        """Put the cursor in the field of the palette."""
        entry = getattr(self, "command_entry", None)
        if entry is not None and entry.get_mapped():
            # Plain grab_focus() selects the whole line, which would make
            # the next keystroke replace the command instead of adding to it.
            entry.grab_focus_without_selecting()
        return False