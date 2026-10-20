# -*- coding: utf-8 -*-
"""What can be written next at a point in the command line."""

from webstudio.actions.registry import get_spec
from webstudio.command_engine.definitions import (
    ACTION_PLACEMENT_KEYS, COMMANDS, KIND_INFO, KINDS, command_steps,
    find_command,
)
from webstudio.command_engine.engine import is_complete
from webstudio.command_engine.language import (
    SEPARATOR, CommandError, advance, escape_piece, options_for, parse_command,
    split_line,
)
from webstudio.command_palette.sources import (
    actions, project_settings, subflows, variables,
)

# A large project can have thousands of actions and variables.  The palette
# still reports the full match count, but only builds a bounded number of rows
# so typing stays responsive.
MAX_VISIBLE_ENTRIES = 100


class CommandCompletionsMixin:
    """The completion engine of the command palette."""

    # -- reading a line ------------------------------------------------------ #
    @staticmethod
    def _argument(argument):
        """One argument of a command line, as a name, a value and its text."""
        if isinstance(argument, tuple):
            key, value = argument
            return {"key": key, "value": value,
                    "raw": f"{key}={escape_piece(value)}"}
        return {"key": None, "value": argument, "raw": escape_piece(argument)}

    def _line_arguments(self, text):
        """Split a command line into committed arguments and the one typed."""
        committed, current = split_line(text)
        return ([self._argument(argument) for argument in committed],
                None if current is None else self._argument(current))

    def _command_path(self, text):
        """How far into the command line the writing has come."""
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

    @staticmethod
    def _limited_entries(entries, limit=MAX_VISIBLE_ENTRIES):
        """A bounded row list plus the total match count."""
        entries = list(entries)
        return entries[:max(0, int(limit))], len(entries)

    # -- what can be written next -------------------------------------------- #
    def _command_entries(self, path, written_text="", looking=""):
        """What can be written at this place in the command line."""
        if not path:
            return [(info["id"], info["summary"],
                     info["id"] + SEPARATOR)
                    for info in KIND_INFO]

        kind = KINDS.get(path[0], path[0])
        if kind not in KINDS.values():
            return []

        if len(path) == 1:
            return [(command["id"].split("/", 1)[1], command["summary"],
                     command["id"].split("/", 1)[1] + SEPARATOR)
                    for command in COMMANDS
                    if command["id"].startswith(f"{kind}/")]

        command = find_command(f"{kind}/{str(path[1]).strip().lower()}")
        if command is None:
            return []
        return self._command_completions(command, written_text)

    def _command_completions(self, command, written_text):
        """The next pieces of a command, taken from its steps."""
        steps = command_steps(command)
        committed, current = split_line(written_text)
        index, provided = advance(steps, committed[2:])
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
            return actions.action_name_entries(typing, more)

        if source == "action_ref":
            return actions.action_choice_entries(
                self, typing, insert_separator=more)

        if source == "action_block_ref":
            return actions.action_choice_entries(
                self, typing, only=actions._is_block,
                insert_separator=more)

        if source == "action_placement":
            if any(key in provided for key in ACTION_PLACEMENT_KEYS):
                return []
            return actions.placement_key_entries(typing)

        if source == "variable_transient":
            return variables.transient_choice_entries(
                self, typing, insert_separator=more)

        if source in ("variable_ref", "variable_dict_ref",
                      "variable_container_ref"):
            exclude_key = str(step.get("exclude_from") or "")
            return variables.variable_choice_entries(
                self, typing, only_dict=source == "variable_dict_ref",
                only_containers=source == "variable_container_ref",
                insert_separator=more,
                exclude=provided.get(exclude_key, "") if exclude_key else "")

        if source in ("variable_new", "whole_number"):
            return self._free_step_entries(step)

        if source == "action_parameters":
            return actions.param_key_entries(
                self,
                provided.get(str(step.get("subject_from") or ""), ""),
                provided, typing,
                allow_placement=bool(step.get("allow_placement")))

        if source == "project_setting":
            return project_settings.project_setting_key_entries(self, typing)

        if source == "subflow_ref":
            return subflows.subflow_choice_entries(
                self, typing, insert_separator=more,
                local_only=bool(step.get("local_only")))

        if source in ("choice", "value"):
            options = options_for(step, provided)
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
            if key in ACTION_PLACEMENT_KEYS:
                only = actions._is_block if key == "parent" else None
                return actions.action_choice_entries(
                    self, value, only=only, insert_separator=more)
            return []

        if source == "action_parameters":
            name, _action = actions.resolve_action(
                self, provided.get(str(step.get("subject_from") or ""), ""))
            spec = get_spec(name)
            param = spec.param(key) if spec is not None else None
            if param is None:
                if (step.get("allow_placement")
                        and key in ACTION_PLACEMENT_KEYS):
                    only = actions._is_block if key == "parent" else None
                    return actions.action_choice_entries(
                        self, value, only=only, insert_separator=True)
                return []
            return actions.param_value_entries(self, param, value)

        if source == "project_setting":
            return project_settings.project_setting_value_entries(
                self, provided, key, value, more)

        if str(step.get("insert") or "") and str(step.get("key")) == key:
            options = options_for(step, provided)
            return self._option_entries(step, options, value, more)
        return []

    @staticmethod
    def _option_entries(step, options, typing, more):
        """The fixed words a step takes, as entries."""
        key = step.get("key")
        needle = str(typing or "").lower()
        separator = SEPARATOR if more else ""
        return [(str(option), f"{step.get('label', key)}: {option}",
                 f"{key}={escape_piece(option)}{separator}")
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

    # -- running ------------------------------------------------------------- #
    def _command_that_can_run(self, written):
        """The command a line asks for, when the line says enough of it."""
        if not written:
            return None
        try:
            command, tail = parse_command(written)
        except CommandError:
            return None
        if not self._command_is_complete(command, tail):
            return None
        return command

    def _command_is_complete(self, command, tail):
        """Whether a command line says everything the command needs."""
        return is_complete(command, tail, self)
