# -*- coding: utf-8 -*-
r"""The command language of the command palette.

A command is a line of text::

    actions\add\Press_Element\locator_strategy=CSS Selector\locator_value=.price

The first part says what is worked on (``actions`` or ``variables``), the
second what is to be done to it, and the rest are the arguments.  A backslash
separates one argument from the next; two backslashes stand for one, so an
argument may hold the separator itself.  An argument that holds an equals
sign is a key and a value; the others are plain words.  Because the separator
is explicit, an argument may hold spaces, ``/`` and the rest of a URL or a
path without quoting.

Every command says, in its own step list, what each argument is: an action
name, an action of the workflow, a variable of the project, one of a few
words, or a free value.  Nothing here -- and nothing in the palette -- knows
what a particular action or variable is; the steps and the action catalog
say it.

The lines are read here and carried out by ``command_handlers``, which is
where the changes to the project live.
"""

import json

from webstudio import variables as variable_module
from webstudio.actions.catalog import (
    ACTION_CATALOG, ParamType, get_spec, normalize_action, validate_action,
)

# What separates one argument of a command line from the next.  A backslash
# is not part of a URL or a Linux path, and -- unlike a space -- is never an
# ordinary character of a value.
SEPARATOR = "\\"


def escape_piece(text):
    """The text of one argument, with the separator in it made literal."""
    return str(text).replace(SEPARATOR, SEPARATOR * 2)


def ends_with_separator(text):
    """Whether a line ends on a separator rather than an escaped one."""
    text = str(text)
    return (len(text) - len(text.rstrip(SEPARATOR))) % 2 == 1


def without_trailing_separator(text):
    """A line with the separator it ends on taken away, if it has one."""
    text = str(text)
    return text[:-1] if ends_with_separator(text) else text


# The names of the actions that can be added.
ACTION_NAMES = [name for group in ACTION_CATALOG.values() for name, _ in group]


class CommandError(Exception):
    """A command line that cannot be carried out."""


# The kinds of thing the commands work on.  Both the singular and the
# plural are understood.
KINDS = {"action": "actions", "actions": "actions",
         "variable": "variables", "variables": "variables"}

# What each kind is, for the first row of the palette.
KIND_INFO = (
    {"id": "actions",
     "summary": "The workflow: its actions, and what may be done to them."},
    {"id": "variables", "summary": "The variables of the project."},
)


# Every command the palette knows: what it is called, how it is written,
# and what each step of it takes.  A step may say:
#
#   key            the name the step is known by
#   label          what to call it on screen
#   source         where the choices come from:
#                    action_name        every action of the catalog
#                    action_ref         an action of the workflow
#                    action_block_ref   an action of the workflow that holds others
#                    action_parameters  the settings of the action chosen before
#                    variable_ref       a variable of the project
#                    variable_dict_ref  a dictionary variable of the project
#                    variable_new       a name that does not exist yet
#                    choice             one of a fixed list of words
#                    value              free text, with optional suggestions
#   insert         the "key=" written in front of a named step
#   subject_from   the earlier step whose subject these choices describe
#   exclude_from   the earlier step whose choice cannot be chosen again
#   options_from   where a fixed list of words comes from
#   dynamic        a step that may take any number of named arguments
#   at_least       how many named arguments a dynamic step needs
#   required       whether the step must be filled in
#
# A command may also name a check that says whether the whole line is ready
# to run.
COMMANDS = [
    {
        "id": "actions/add",
        "name": "Add an action",
        "syntax": "actions\\add\\<action name>\\<setting>=<value>",
        "summary": "Add an action to the end of the workflow.",
        "params": {
            "kind": "action_catalog",
            "check": "action.add",
            "steps": [
                {"key": "action", "label": "Action name", "required": True,
                 "source": "action_name"},
                {"key": "params", "label": "Action settings", "dynamic": True,
                 "at_least": 0, "source": "action_parameters",
                 "subject_from": "action"},
            ],
        },
    },
    {
        "id": "actions/edit",
        "name": "Edit an action",
        "syntax": "actions\\edit\\<id>\\<setting>=<value>",
        "summary": "Change what an action does.",
        "params": {
            "kind": "action_ref",
            "check": "action.edit",
            "steps": [
                {"key": "action", "label": "Action id to edit",
                 "required": True, "source": "action_ref"},
                {"key": "params", "label": "Action settings", "dynamic": True,
                 "at_least": 1, "source": "action_parameters",
                 "subject_from": "action"},
            ],
        },
    },
    {
        "id": "actions/delete",
        "name": "Delete an action",
        "syntax": "actions\\delete\\<id>",
        "summary": "Take an action out of the workflow.",
        "params": {
            "kind": "action_ref",
            "steps": [
                {"key": "action", "label": "Action id to delete",
                 "required": True, "source": "action_ref"},
            ],
        },
    },
    {
        "id": "actions/parent",
        "name": "Nest an action",
        "syntax": "actions\\parent\\<child id>\\<parent id>",
        "summary": "Put an action inside another one.",
        "params": {
            "kind": "action_ref",
            "check": "action.parent",
            "steps": [
                {"key": "action", "label": "Child action id",
                 "required": True, "source": "action_ref"},
                {"key": "parent", "label": "Parent block id",
                 "required": True, "source": "action_block_ref"},
            ],
        },
    },
    {
        "id": "actions/unparent",
        "name": "Unnest an action",
        "syntax": "actions\\unparent\\<id>",
        "summary": "Take an action out of the one that holds it.",
        "params": {
            "kind": "action_ref",
            "check": "action.unparent",
            "steps": [
                {"key": "action", "label": "Action id to unnest",
                 "required": True, "source": "action_ref"},
            ],
        },
    },
    {
        "id": "actions/moveup",
        "name": "Move an action up",
        "syntax": "actions\\moveup\\<id>",
        "summary": "Move an action one place up.",
        "params": {
            "kind": "action_ref",
            "steps": [
                {"key": "action", "label": "Action id to move up",
                 "required": True, "source": "action_ref"},
            ],
        },
    },
    {
        "id": "actions/movedown",
        "name": "Move an action down",
        "syntax": "actions\\movedown\\<id>",
        "summary": "Move an action one place down.",
        "params": {
            "kind": "action_ref",
            "steps": [
                {"key": "action", "label": "Action id to move down",
                 "required": True, "source": "action_ref"},
            ],
        },
    },
    {
        "id": "variables/add",
        "name": "Add a variable",
        "syntax": "variables\\add\\name=<name>\\type=<type>\\value=<value>",
        "summary": "Add a variable to the project.",
        "params": {
            "kind": "variable_create",
            "check": "variable.add",
            "steps": [
                {"key": "name", "label": "Variable name (spaces become _)",
                 "required": True, "insert": "name=",
                 "source": "variable_new"},
                {"key": "type", "label": "Variable type", "required": True,
                 "insert": "type=", "source": "choice",
                 "options_from": "variable.types"},
                {"key": "value", "label": "Variable value",
                 "insert": "value=", "source": "value",
                 "options_from": "variable.values"},
            ],
        },
    },
    {
        "id": "variables/edit",
        "name": "Edit a variable",
        "syntax": "variables\\edit\\<name>\\value=<value>",
        "summary": "Give a variable another value.",
        "params": {
            "kind": "variable_ref",
            "check": "variable.edit",
            "steps": [
                {"key": "name", "label": "Variable name", "required": True,
                 "source": "variable_ref"},
                {"key": "value", "label": "New value", "required": True,
                 "insert": "value=", "source": "value"},
            ],
        },
    },
    {
        "id": "variables/delete",
        "name": "Delete a variable",
        "syntax": "variables\\delete\\<name>",
        "summary": "Take a variable out of the project.",
        "params": {
            "kind": "variable_ref",
            "steps": [
                {"key": "name", "label": "Variable to delete",
                 "required": True, "source": "variable_ref"},
            ],
        },
    },
    {
        "id": "variables/parent",
        "name": "Nest a variable",
        "syntax": "variables\\parent\\<name>\\<parent variable>",
        "summary": "Put a variable inside a dictionary variable.",
        "params": {
            "kind": "variable_ref",
            "check": "variable.parent",
            "steps": [
                {"key": "name", "label": "Variable to nest",
                 "required": True, "source": "variable_ref"},
                {"key": "parent", "label": "Parent dictionary variable",
                 "required": True, "source": "variable_dict_ref",
                 "exclude_from": "name"},
            ],
        },
    },
    {
        "id": "variables/unparent",
        "name": "Unnest a variable",
        "syntax": "variables\\unparent\\<name>",
        "summary": "Take a variable out of the one that holds it.",
        "params": {
            "kind": "variable_ref",
            "check": "variable.unparent",
            "steps": [
                {"key": "name", "label": "Variable to unnest",
                 "required": True, "source": "variable_ref"},
            ],
        },
    },
    {
        "id": "variables/moveup",
        "name": "Move a variable up",
        "syntax": "variables\\moveup\\<name>",
        "summary": "Move a variable one place up.",
        "params": {
            "kind": "variable_ref",
            "steps": [
                {"key": "name", "label": "Variable to move up",
                 "required": True, "source": "variable_ref"},
            ],
        },
    },
    {
        "id": "variables/movedown",
        "name": "Move a variable down",
        "syntax": "variables\\movedown\\<name>",
        "summary": "Move a variable one place down.",
        "params": {
            "kind": "variable_ref",
            "steps": [
                {"key": "name", "label": "Variable to move down",
                 "required": True, "source": "variable_ref"},
            ],
        },
    },
]


def find_command(command_id):
    """The command with that name, or ``None``."""
    for command in COMMANDS:
        if command["id"] == command_id:
            return command
    return None


def command_steps(command):
    """The steps of a command, in order."""
    return (command.get("params") or {}).get("steps") or []


# --------------------------------------------------------------------------- #
# Reading a line
# --------------------------------------------------------------------------- #
def _looks_like_key(part):
    """Whether a piece of a command line is a key and its value."""
    key = part.partition("=")[0].strip()
    if not key:
        return False
    return all(character.isalnum() or character in "_-."
               for character in key)


def _split_pieces(line):
    """Split a line at its unescaped separators.

    Two separators in a row stand for one, so a value may hold the separator
    itself.  Returns the pieces and whether the line ends on a separator (and
    so is between arguments).
    """
    pieces = []
    current = []
    between = False
    index = 0
    while index < len(line):
        character = line[index]
        if character != SEPARATOR:
            current.append(character)
            between = False
            index += 1
            continue
        if index + 1 < len(line) and line[index + 1] == SEPARATOR:
            current.append(SEPARATOR)
            between = False
            index += 2
            continue
        pieces.append("".join(current))
        current = []
        between = True
        index += 1
    pieces.append("".join(current))
    return pieces, between


def split_line(text):
    """Split a command line into its committed arguments and the one typed.

    The last argument is the one being typed, unless the line ends with a
    separator.  Returns ``(arguments, current)``; ``current`` is ``None``
    when the line is between arguments.
    """
    line = str(text or "")
    raw, between = _split_pieces(line)

    arguments = []
    for piece in raw:
        piece = piece.strip()
        if not piece:
            continue
        if "=" in piece and _looks_like_key(piece):
            key, _, value = piece.partition("=")
            arguments.append((key.strip(), value.strip()))
        else:
            arguments.append(piece)

    if arguments and not between:
        return arguments[:-1], arguments[-1]
    return arguments, None


def split_arguments(text):
    """Split the tail of a command line into its arguments.

    A piece that holds an equals sign is a key and a value; the others are
    plain words.  The separator is explicit, so a value may hold spaces and
    slashes without quoting.
    """
    committed, current = split_line(text)
    return committed if current is None else committed + [current]


def words(arguments):
    """The plain words among some arguments."""
    return [item for item in arguments if isinstance(item, str)]


def pairs(arguments):
    """The key and value pairs among some arguments."""
    return [item for item in arguments if isinstance(item, tuple)]


def read_action_name(text):
    """Read the name of an action, which is the first word of the rest.

    Returns the name and whatever was left of the line.
    """
    text = str(text or "").strip()
    lowered = text.lower()
    for name in sorted(ACTION_NAMES, key=len, reverse=True):
        if lowered.startswith(name.lower()):
            return name, text[len(name):].lstrip(SEPARATOR)
    head, _, tail = text.partition(SEPARATOR)
    return head.strip(), tail


def canonical_action_name(name):
    """The catalog's spelling of an action name."""
    text = str(name or "").strip()
    if text in ACTION_NAMES:
        return text
    for candidate in ACTION_NAMES:
        if candidate.lower() == text.lower():
            return candidate
    return text


def parse_command(text):
    """Read a command line.

    Returns the command that was asked for and the rest of the line, which
    the command reads as it needs to.  Raises :class:`CommandError` when
    the line cannot be read.
    """
    text = str(text or "").strip()
    if not text:
        raise CommandError("There is nothing to run.")

    if SEPARATOR not in text and "/" in text:
        first = text.partition("/")[0].strip().lower()
        if first in KINDS:
            raise CommandError(
                "Write \\ between the parts of a command, not /: "
                "for example, actions\\add\\Open_URL.")

    head, _, tail = text.partition(SEPARATOR)
    kind = KINDS.get(head.strip().lower())
    if kind is None:
        raise CommandError(
            f"\"{head.strip()}\" is not something the palette can work on.")

    verb, _, rest = tail.partition(SEPARATOR)
    command = find_command(f"{kind}/{verb.strip().lower()}")
    if command is None:
        raise CommandError(
            f"There is no command called \"{kind}/{verb.strip()}\".")

    return command, rest


# --------------------------------------------------------------------------- #
# Filling the steps of a command
# --------------------------------------------------------------------------- #
def advance(steps, arguments):
    """How many steps a list of arguments fills, and with what.

    Returns ``(index, provided)``: how many steps are done, and the values
    they took, by step key.  A dynamic step keeps taking named arguments
    without moving on.
    """
    index = 0
    provided = {}
    for argument in arguments:
        if index >= len(steps):
            break
        step = steps[index]

        if step.get("dynamic"):
            if isinstance(argument, tuple):
                provided[argument[0]] = argument[1]
                continue
            index += 1
            if index >= len(steps):
                break
            step = steps[index]

        key = step.get("key")
        if step.get("insert"):
            if isinstance(argument, tuple) and argument[0] == key:
                provided[key] = argument[1]
                index += 1
        elif isinstance(argument, str):
            provided[key] = argument
            index += 1
    return index, provided


def provided_settings(command, provided):
    """The named arguments of a command that are not steps of their own."""
    step_keys = {step.get("key") for step in command_steps(command)}
    return {key: value for key, value in provided.items()
            if key not in step_keys}


# --------------------------------------------------------------------------- #
# What the choices of a step are
# --------------------------------------------------------------------------- #
OPTION_SOURCES = {
    "variable.types": variable_module.type_names,
    "variable.values": variable_module.value_choices,
}


def options_for(step, provided):
    """The fixed words a step takes, given what has been filled in."""
    source = str(step.get("options_from") or "")
    supplier = OPTION_SOURCES.get(source)
    if supplier is None:
        return []
    return [str(option) for option in supplier(provided)]


# --------------------------------------------------------------------------- #
# Whether a line says enough
# --------------------------------------------------------------------------- #
def _settings_of(command, provided):
    """The action settings among the values a line provided."""
    return provided_settings(command, provided)


def project_defaults(project, name):
    """The settings a project chooses for an action.

    A setting may name a project setting it follows (the default selector,
    for example); the project's value is used when the action does not give
    one.
    """
    config = getattr(project, "webdriver_config", None)
    spec = get_spec(name)
    if not isinstance(config, dict) or spec is None:
        return {}
    return {param.key: config[param.project_default]
            for param in spec.params
            if param.project_default and config.get(param.project_default)}


def coerce_setting(param, value):
    """A written setting in the shape the action stores.

    The command line is text, but a few settings hold a list, a dictionary
    or a truth value.  The schema says which, so a dialog and the palette
    can write the same setting and the action gets the same shape.
    """
    if param is None:
        return value

    if param.type is ParamType.VARIABLE:
        if value is None:
            return ""
        if not isinstance(value, str):
            return value
        clean = value.strip().lstrip("@")
        return "@" + clean if clean and param.ref_prefix == "@" else clean

    if param.type is ParamType.BOOLEAN:
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)

    if param.type is ParamType.FILE_LIST:
        if isinstance(value, list):
            return [str(item).strip().lstrip("@")
                    for item in value if str(item).strip()]
        text = str(value or "").strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                parsed = json.loads(text)
            except (TypeError, ValueError):
                parsed = None
            if isinstance(parsed, list):
                return [str(item).strip().lstrip("@")
                        for item in parsed if str(item).strip()]
        return [line.strip().lstrip("@")
                for line in text.splitlines() if line.strip()]

    if param.type is ParamType.FIELD_LIST:
        if isinstance(value, list):
            return value
        text = str(value or "").strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                parsed = json.loads(text)
            except (TypeError, ValueError):
                parsed = None
            if isinstance(parsed, list):
                return parsed
        from webstudio.ai import parse_field_lines
        return parse_field_lines(text)

    return value


def encode_setting(param, value):
    """One setting as the text written after ``key=`` on a command line."""
    if param is None:
        return "" if value is None else str(value)
    if param.type is ParamType.FIELD_LIST:
        if isinstance(value, str):
            return value
        return json.dumps(value or [], ensure_ascii=False)
    if param.type is ParamType.FILE_LIST:
        if isinstance(value, str):
            return value
        return json.dumps([str(item) for item in (value or [])],
                          ensure_ascii=False)
    if param.type is ParamType.BOOLEAN:
        if isinstance(value, str):
            return "true" if value.strip().lower() in (
                "1", "true", "yes", "on") else "false"
        return "true" if value else "false"
    if value is None:
        return ""
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def action_command(action, is_new=False):
    """The command line that adds or changes an action.

    A dialog builds the whole action, asks for this line, and lets the
    command engine carry it out.  Every setting of the schema is written, so
    the line says exactly what the form showed -- including a setting the
    user emptied.
    """
    name = str(action.get("name") or "")
    spec = get_spec(name)
    if spec is None:
        raise CommandError(f"There is no action called \"{name}\".")

    if is_new:
        pieces = ["actions", "add", name]
    else:
        action_id = str(action.get("id") or "").strip()
        if not action_id:
            raise CommandError("This action has no id, so it cannot be changed.")
        pieces = ["actions", "edit", action_id]

    for param in spec.params:
        value = action.get(param.key, param.default)
        pieces.append(f"{param.key}={encode_setting(param, value)}")
    return SEPARATOR.join(escape_piece(piece) for piece in pieces)


def action_with_settings(project, action, settings):
    """An action with the project's choices and the written settings applied.

    What the action already holds wins over the project's choice, except
    where it holds nothing; what was written wins over both.  The schema
    fills in the rest.
    """
    merged = dict(action)
    for key, value in project_defaults(
            project, str(merged.get("name") or "")).items():
        if merged.get(key) in (None, ""):
            merged[key] = value
    spec = get_spec(str(merged.get("name") or ""))
    for key, value in settings.items():
        param = spec.param(key) if spec is not None else None
        if param is None and spec is not None:
            for candidate in spec.params:
                if key in candidate.aliases:
                    param = candidate
                    break
        target_key = param.key if param is not None else key
        merged[target_key] = coerce_setting(param, value)
    return normalize_action(merged)


def setting_keys(name, settings):
    """The settings a line gives, with legacy spellings turned into keys."""
    keys = set(settings)
    spec = get_spec(name)
    if spec is not None:
        for param in spec.params:
            if param.key in settings or any(
                    alias in settings for alias in param.aliases):
                keys.add(param.key)
    return keys


def _check_action_add(provided, project, command):
    """Whether the action described by the line is one that can run."""
    name = canonical_action_name(provided.get("action"))
    if get_spec(name) is None:
        return False
    action = action_with_settings(
        project, {"name": name}, _settings_of(command, provided))
    return not validate_action(
        action, variables=getattr(project, "variables", None))


def _check_action_edit(provided, project, command):
    """Whether the action, changed as the line says, could run."""
    if project is None:
        return False
    try:
        _path, action = action_path(project.actions,
                                    provided.get("action"))
    except CommandError:
        return False
    settings = _settings_of(command, provided)
    merged = action_with_settings(project, action, settings)
    keys = setting_keys(str(action.get("name") or ""), settings)
    return not validate_action(
        merged, only=keys, variables=getattr(project, "variables", None))


def _check_action_parent(provided, project, command):
    """Whether the action can go inside the block that was named."""
    if project is None:
        return False
    try:
        _child_path, child = action_path(project.actions,
                                         provided.get("action"))
        _parent_path, parent = action_path(project.actions,
                                           provided.get("parent"))
    except CommandError:
        return False
    if parent is child or holds(child, parent):
        return False
    return is_block_action(parent)


def _check_action_unparent(provided, project, command):
    """Whether the action sits inside another one."""
    if project is None:
        return False
    try:
        path, _action = action_path(project.actions, provided.get("action"))
    except CommandError:
        return False
    return len(path) >= 2


def _check_variable_add(provided, project, command):
    """Whether the variable described by the line can be made."""
    name = variable_module.normalize_name(provided.get("name"))
    type_name = str(provided.get("type") or "").strip().lower()
    if variable_module.name_problem(name):
        return False
    if type_name not in variable_module.BY_NAME:
        return False
    if project is not None and name in project.variables:
        return False
    value = str(provided.get("value") or "")
    if variable_module.needs_value(type_name):
        return bool(value.strip()) and variable_module.parses(type_name, value)
    return True


def _check_variable_edit(provided, project, command):
    """Whether the new value fits the variable it is meant for."""
    if project is None:
        return False
    name = str(provided.get("name") or "").strip()
    value = str(provided.get("value") or "")
    if not name or not value.strip():
        return False
    try:
        _parent, _key, old_value = find_variable(project.variables, name)
    except CommandError:
        return False
    return variable_module.parses_like(value, old_value)


def _check_variable_parent(provided, project, command):
    """Whether the variable can go inside the one that was named."""
    if project is None:
        return False
    try:
        parent, key, value = find_variable(project.variables,
                                           provided.get("name"))
        holder, _holder_key, holder_value = find_variable(
            project.variables, provided.get("parent"))
    except CommandError:
        return False
    if not isinstance(holder_value, dict):
        return False
    if variable_module.holds_value(value, holder_value):
        return False
    return holder is parent or key not in holder_value


def _check_variable_unparent(provided, project, command):
    """Whether the variable sits inside another one, and can come out."""
    if project is None:
        return False
    try:
        parent, key, _value = find_variable(project.variables,
                                            provided.get("name"))
    except CommandError:
        return False
    return parent is not project.variables and key not in project.variables


CHECKS = {
    "action.add": _check_action_add,
    "action.edit": _check_action_edit,
    "action.parent": _check_action_parent,
    "action.unparent": _check_action_unparent,
    "variable.add": _check_variable_add,
    "variable.edit": _check_variable_edit,
    "variable.parent": _check_variable_parent,
    "variable.unparent": _check_variable_unparent,
}


def is_complete(command, tail, project=None):
    """Whether a command line says everything the command needs.

    ``project`` is the window (or anything with ``actions`` and
    ``variables``); it lets a check look at what a change would become.
    """
    steps = command_steps(command)
    index, provided = advance(steps, split_arguments(tail))
    extra = provided_settings(command, provided)

    for position, step in enumerate(steps):
        if step.get("dynamic"):
            if len(extra) < int(step.get("at_least") or 0):
                return False
            continue
        if not step.get("required"):
            continue
        if position > index:
            return False
        key = step.get("key")
        if not str(provided.get(key) or "").strip():
            return False

    check_name = (command.get("params") or {}).get("check")
    if check_name:
        checker = CHECKS.get(str(check_name))
        if checker is None:
            return False
        return bool(checker(provided, project, command))
    return True


# --------------------------------------------------------------------------- #
# Finding things in the project
# --------------------------------------------------------------------------- #
def action_path(actions, reference):
    """Find an action by its id (``a3``).

    Returns ``(path, action)``: the list of positions that lead to it, and
    the action itself.  Raises :class:`CommandError` when there is no such
    action.
    """
    wanted = str(reference or "").strip().lstrip("#@").lower()
    if not wanted:
        raise CommandError("No action id was given.")

    def walk(items, prefix):
        for index, action in enumerate(items):
            path = prefix + [index + 1]
            yield path, action
            children = action.get("children")
            if isinstance(children, list):
                yield from walk(children, path)

    for path, action in walk(actions or [], []):
        if str(action.get("id", "")).lower() == wanted:
            return path, action
    raise CommandError(f"There is no action with the id \"{reference}\".")


def walk_actions(actions, parent=None, depth=0):
    """Every action of the workflow, with the one that holds it."""
    for action in actions or []:
        yield action, parent, depth
        children = action.get("children")
        if isinstance(children, list):
            yield from walk_actions(children, action, depth + 1)


def is_block_action(action):
    """Whether an action of a workflow holds other actions."""
    spec = get_spec(str(action.get("name") or ""))
    if spec is not None:
        return spec.is_block
    return isinstance(action.get("children"), list)


def action_list(actions, path):
    """The list that holds the action at that path."""
    items = actions
    for step in path[:-1]:
        if not isinstance(items, list) or len(items) < step:
            raise CommandError("That action is not there any more.")
        children = items[step - 1].get("children")
        if not isinstance(children, list):
            raise CommandError("That action cannot hold other actions.")
        items = children
    return items


def holds(container, action):
    """Whether an action is somewhere inside another one."""
    children = container.get("children")
    if not isinstance(children, list):
        return False
    return any(child is action or holds(child, action) for child in children)


def _search_variable(container, name, found):
    """Look for a variable of that name anywhere inside a container."""
    if isinstance(container, dict):
        for key, value in container.items():
            if str(key) == name:
                found.append((container, key, value))
            _search_variable(value, name, found)
    elif isinstance(container, list):
        for value in container:
            _search_variable(value, name, found)
    return found


def find_variable(variables, reference):
    """Find a variable in the project.

    A variable is named by its path (``name`` for one of the top level,
    ``parent.child`` for one inside a dictionary).  A name that is held
    inside a dictionary is found as well, as long as there is only one of
    it.

    Returns ``(parent, key, value)``: the dictionary that holds it, the key
    it is held under, and its value.  Raises :class:`CommandError` when
    there is no such variable.
    """
    reference = str(reference or "").strip()
    if not reference:
        raise CommandError("No variable was named.")

    segments = [part for part in reference.split(".") if part]
    parent = variables
    for segment in segments[:-1]:
        if not isinstance(parent, dict) or segment not in parent:
            parent = None
            break
        parent = parent[segment]
    key = segments[-1]
    if isinstance(parent, dict) and key in parent:
        return parent, key, parent[key]

    # The name may be of a variable that is held inside a dictionary.
    found = _search_variable(variables, segments[-1], [])
    if len(found) == 1:
        return found[0]
    if len(found) > 1:
        raise CommandError(
            f"There are several variables called \"{segments[-1]}\".")
    raise CommandError(f"There is no variable called \"{reference}\".")


def match_commands(text):
    """The commands that fit what has been written."""
    text = str(text or "").strip().lower()
    if not text:
        return list(COMMANDS)
    matches = []
    for command in COMMANDS:
        haystack = (f"{command['id']} {command['name']} {command['syntax']} "
                    f"{command['summary']}").lower()
        if text in haystack:
            matches.append(command)
    return matches
