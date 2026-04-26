# -*- coding: utf-8 -*-
r"""The command language of the command palette.

A command is a line of text::

    actions\add\Press_Element\locator_strategy=CSS Selector\locator_value=.price

The first part says what is worked on (``actions``, ``variables``, ``edit``
or ``settings``), the second what is to be done to it, and the rest are the
arguments.  A backslash separates one argument from the next; two backslashes
stand for one, so an argument may hold the separator itself.  An argument
that holds an equals sign is a key and a value; the others are plain words.
Because the separator is explicit, an argument may hold spaces, ``/`` and the
rest of a URL or a path without quoting.

Every command says, in its own step list, what each argument is: an action
name, an action of the workflow, a variable of the project, a project
setting, one of a few words, or a free value.  Nothing here -- and nothing in
the palette -- knows what a particular action or variable is; the steps and
the action catalog say it.

The lines are read here and carried out by ``command_handlers``, which is
where the changes to the project live.
"""

import json
import os

from webstudio import variables as variable_module
from webstudio.actions.catalog import (
    ACTION_CATALOG, ParamType, get_spec, normalize_action, validate_action,
)
from webstudio.config import DEFAULT_SELECTORS
from webstudio.state import is_safe_project_name, strip_project_extension

# What separates one argument of a command line from the next.  A backslash
# is not part of a URL or a Linux path, and -- unlike a space -- is never an
# ordinary character of a value.
SEPARATOR = "\\"


def escape_piece(text):
    """The text of one argument, with the separator in it made literal."""
    return str(text).replace(SEPARATOR, SEPARATOR * 2)


def settings_command(settings):
    """A ``settings\\set`` line for ``(key, value)`` pairs.

    The dialog and the palette both use this, so values that contain the
    command separator are escaped in exactly one place.
    """
    items = settings.items() if isinstance(settings, dict) else settings
    pieces = ["settings", "set"]
    for key, value in items:
        pieces.append(f"{key}={value}")
    return SEPARATOR.join(escape_piece(piece) for piece in pieces)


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
         "variable": "variables", "variables": "variables",
         "edit": "edit", "edits": "edit",
         "setting": "settings", "settings": "settings"}

# What each kind is, for the first row of the palette.
KIND_INFO = (
    {"id": "actions",
     "summary": "The workflow: its actions, and what may be done to them."},
    {"id": "variables", "summary": "The variables of the project."},
    {"id": "edit",
     "summary": "Undo, redo, save, and copy or paste workflow actions."},
    {"id": "settings",
     "summary": "The open project's name, lock and browser settings."},
)

# How an action being added (or pasted) is placed in the workflow.
ACTION_PLACEMENT_KEYS = ("parent", "under", "above")
PLACEMENT_LABELS = {
    "parent": "Append inside the block",
    "under": "Insert after the action",
    "above": "Insert before the action",
}

# The project settings a command may change.  These are the same controls the
# Project Settings page offers, so the two paths cannot drift apart.
PROJECT_SETTING_KEYS = (
    "project_name", "lock", "browser", "profile", "verbose_logging",
    "default_selector",
)
PROJECT_SETTING_LABELS = {
    "project_name": "Project name",
    "lock": "Lock editing",
    "browser": "Browser",
    "profile": "Profile",
    "verbose_logging": "Verbose logging",
    "default_selector": "Default selector",
}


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
#                    action_placement   parent=, under= or above= for a paste
#                    variable_ref       a variable of the project
#                    variable_dict_ref  a dictionary variable of the project
#                    variable_container_ref  a dictionary or list variable
#                    variable_new       a name that does not exist yet
#                    project_setting    one of the project's own settings
#                    whole_number       a number typed by hand
#                    choice             one of a fixed list of words
#                    value              free text, with optional suggestions
#   insert         the "key=" written in front of a named step
#   subject_from   the earlier step whose subject these choices describe
#   exclude_from   the earlier step whose choice cannot be chosen again
#   options_from   where a fixed list of words comes from
#   dynamic        a step that may take any number of named arguments
#   at_least       how many named arguments a dynamic step needs
#   required       whether the step must be filled in
#   allow_empty    whether a value may be written as an empty string
#   allow_placement  whether parent=/under=/above= may be written too
#
# A command may also name a check that says whether the whole line is ready
# to run.
COMMANDS = [
    {
        "id": "actions/add",
        "name": "Add an action",
        "syntax": "actions\\add\\<action name>\\<setting>=<value>",
        "summary": "Add an action to the end of the workflow, inside a block, "
                   "or beside another action with parent=/under=/above=.",
        "params": {
            "kind": "action_catalog",
            "check": "action.add",
            "steps": [
                {"key": "action", "label": "Action name", "required": True,
                 "source": "action_name"},
                {"key": "params", "label": "Action settings", "dynamic": True,
                 "at_least": 0, "source": "action_parameters",
                 "subject_from": "action", "allow_placement": True},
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
            "check": "action.delete",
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
        "id": "actions/move_above",
        "name": "Move an action above another",
        "syntax": "actions\\move_above\\<id>\\<target id>",
        "summary": "Put an action just above another one, in the same block.",
        "params": {
            "kind": "action_ref",
            "check": "action.move",
            "steps": [
                {"key": "action", "label": "Action id to move",
                 "required": True, "source": "action_ref"},
                {"key": "target", "label": "Action id to move it above",
                 "required": True, "source": "action_ref"},
            ],
        },
    },
    {
        "id": "actions/move_under",
        "name": "Move an action under another",
        "syntax": "actions\\move_under\\<id>\\<target id>",
        "summary": "Put an action just under another one, in the same block.",
        "params": {
            "kind": "action_ref",
            "check": "action.move",
            "steps": [
                {"key": "action", "label": "Action id to move",
                 "required": True, "source": "action_ref"},
                {"key": "target", "label": "Action id to move it under",
                 "required": True, "source": "action_ref"},
            ],
        },
    },
    {
        "id": "actions/move_up",
        "name": "Move an action up",
        "syntax": "actions\\move_up\\<id>\\count=<count>",
        "summary": "Move an action up; the count defaults to one place.",
        "params": {
            "kind": "action_ref",
            "check": "action.move_count",
            "steps": [
                {"key": "action", "label": "Action id to move up",
                 "required": True, "source": "action_ref"},
                {"key": "count", "label": "How many places (default 1)",
                 "source": "whole_number", "insert": "count="},
            ],
        },
    },
    {
        "id": "actions/move_down",
        "name": "Move an action down",
        "syntax": "actions\\move_down\\<id>\\count=<count>",
        "summary": "Move an action down; the count defaults to one place.",
        "params": {
            "kind": "action_ref",
            "check": "action.move_count",
            "steps": [
                {"key": "action", "label": "Action id to move down",
                 "required": True, "source": "action_ref"},
                {"key": "count", "label": "How many places (default 1)",
                 "source": "whole_number", "insert": "count="},
            ],
        },
    },
    {
        "id": "variables/add",
        "name": "Add a variable",
        "syntax": "variables\\add\\path=<path>\\type=<type>\\value=<value>",
        "summary": "Add a variable or container item at a path.",
        "params": {
            "kind": "variable_create",
            "check": "variable.add",
            "steps": [
                {"key": "path", "label": "Variable path (spaces become _)",
                 "required": True, "insert": "path=",
                 "source": "variable_new", "accepts": ("name",)},
                {"key": "type", "label": "Variable type", "required": True,
                 "insert": "type=", "source": "choice",
                 "options_from": "variable.types"},
                {"key": "value", "label": "Variable value",
                 "insert": "value=", "source": "value", "allow_empty": True,
                 "options_from": "variable.values"},
                {"key": "parent", "label": "Parent container (legacy)",
                 "insert": "parent=", "source": "variable_ref"},
            ],
        },
    },
    {
        "id": "variables/edit",
        "name": "Edit a variable",
        "syntax": "variables\\edit\\<name>\\value=<value>\\rename=<new name>",
        "summary": "Give a variable another value or name.",
        "params": {
            "kind": "variable_ref",
            "check": "variable.edit",
            "steps": [
                {"key": "name", "label": "Variable name", "required": True,
                 "source": "variable_ref"},
                {"key": "value", "label": "New value", "required": True,
                 "insert": "value=", "source": "value", "allow_empty": True},
                {"key": "rename", "label": "New name",
                 "insert": "rename=", "source": "variable_new"},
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
            "check": "variable.delete",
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
        "summary": "Put a variable inside a dictionary or list variable.",
        "params": {
            "kind": "variable_ref",
            "check": "variable.parent",
            "steps": [
                {"key": "name", "label": "Variable to nest",
                 "required": True, "source": "variable_ref"},
                {"key": "parent", "label": "Parent container variable",
                 "required": True, "source": "variable_container_ref",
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
        "id": "variables/move_above",
        "name": "Move a variable above another",
        "syntax": "variables\\move_above\\<name>\\<target name>",
        "summary": "Put a variable just above another one, in that variable's container.",
        "params": {
            "kind": "variable_ref",
            "check": "variable.move",
            "steps": [
                {"key": "name", "label": "Variable to move",
                 "required": True, "source": "variable_ref"},
                {"key": "target", "label": "Variable to move it above",
                 "required": True, "source": "variable_ref"},
            ],
        },
    },
    {
        "id": "variables/move_under",
        "name": "Move a variable under another",
        "syntax": "variables\\move_under\\<name>\\<target name>",
        "summary": "Put a variable just under another one, in that variable's container.",
        "params": {
            "kind": "variable_ref",
            "check": "variable.move",
            "steps": [
                {"key": "name", "label": "Variable to move",
                 "required": True, "source": "variable_ref"},
                {"key": "target", "label": "Variable to move it under",
                 "required": True, "source": "variable_ref"},
            ],
        },
    },
    {
        "id": "variables/move_up",
        "name": "Move a variable up",
        "syntax": "variables\\move_up\\<name>\\count=<count>",
        "summary": "Move a variable up; the count defaults to one place.",
        "params": {
            "kind": "variable_ref",
            "check": "variable.move_count",
            "steps": [
                {"key": "name", "label": "Variable to move up",
                 "required": True, "source": "variable_ref"},
                {"key": "count", "label": "How many places (default 1)",
                 "source": "whole_number", "insert": "count="},
            ],
        },
    },
    {
        "id": "variables/move_down",
        "name": "Move a variable down",
        "syntax": "variables\\move_down\\<name>\\count=<count>",
        "summary": "Move a variable down; the count defaults to one place.",
        "params": {
            "kind": "variable_ref",
            "check": "variable.move_count",
            "steps": [
                {"key": "name", "label": "Variable to move down",
                 "required": True, "source": "variable_ref"},
                {"key": "count", "label": "How many places (default 1)",
                 "source": "whole_number", "insert": "count="},
            ],
        },
    },
    {
        "id": "edit/undo",
        "name": "Undo the last change",
        "syntax": "edit\\undo",
        "summary": "Undo the last action or variable change.",
        "params": {
            "kind": "edit",
            "check": "edit.undo",
            "steps": [],
        },
    },
    {
        "id": "edit/redo",
        "name": "Redo the last undone change",
        "syntax": "edit\\redo",
        "summary": "Put back the last change that was undone.",
        "params": {
            "kind": "edit",
            "check": "edit.redo",
            "steps": [],
        },
    },
    {
        "id": "edit/save",
        "name": "Save the project",
        "syntax": "edit\\save",
        "summary": "Write the current project to disk.",
        "params": {
            "kind": "edit",
            "steps": [],
        },
    },
    {
        "id": "edit/copy_to_clipboard",
        "name": "Copy an action",
        "syntax": "edit\\copy_to_clipboard\\<id>",
        "summary": "Copy an action and everything inside it to the action "
                   "clipboard.",
        "params": {
            "kind": "edit",
            "check": "edit.copy",
            "steps": [
                {"key": "action", "label": "Action id to copy",
                 "required": True, "source": "action_ref"},
            ],
        },
    },
    {
        "id": "edit/paste",
        "name": "Paste the copied action",
        "syntax": "edit\\paste, edit\\paste\\parent=<id>, "
                  "edit\\paste\\under=<id> or above=<id>",
        "summary": "Paste the copied action at the end of the workflow, "
                   "inside a block, or just above or under another action.",
        "params": {
            "kind": "edit",
            "check": "edit.paste",
            "steps": [
                {"key": "placement", "label": "Paste placement",
                 "dynamic": True, "at_least": 0,
                 "source": "action_placement"},
            ],
        },
    },
    {
        "id": "settings/set",
        "name": "Change project settings",
        "syntax": "settings\\set\\<setting>=<value>",
        "summary": "Set the project name, lock, browser, profile, verbose "
                   "logging or default selector.",
        "params": {
            "kind": "project_settings",
            "check": "settings.set",
            "steps": [
                {"key": "values", "label": "Project setting",
                 "dynamic": True, "at_least": 1,
                 "source": "project_setting"},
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
            accepted = (key, *(step.get("accepts") or ()))
            if isinstance(argument, tuple) and argument[0] in accepted:
                provided[key] = argument[1]
                if argument[0] != key:
                    # Remember whether the old name= spelling was used.  A
                    # name is checked as a name, not as a dotted path.
                    provided[f"_alias_{key}"] = argument[0]
                index += 1
        elif isinstance(argument, str):
            provided[key] = argument
            index += 1
    return index, provided


def provided_settings(command, provided):
    """The named arguments of a command that are not steps of their own."""
    step_keys = {step.get("key") for step in command_steps(command)}
    return {key: value for key, value in provided.items()
            if key not in step_keys and not key.startswith("_")}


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


def canonical_selector(value):
    """The project's spelling of a default selector, or ``None``."""
    text = str(value or "").strip()
    for option in DEFAULT_SELECTORS:
        if text.lower() == option.lower():
            return option
    return None


def browser_choices():
    """Every browser a project can choose, with the built-in one first."""
    from webstudio.browser import profiles as browser_profiles
    return browser_profiles.selectable_browsers()


def resolve_browser(value):
    """An installed browser record named by a label or, if unique, a name."""
    text = str(value or "").strip()
    if not text:
        raise CommandError("Name a browser to select.")
    choices = browser_choices()
    lowered = text.lower()
    labels = [item for item in choices
              if str(item.get("label", "")).lower() == lowered]
    if len(labels) == 1:
        return labels[0]
    names = [item for item in choices
             if str(item.get("name", "")).lower() == lowered]
    if len(names) == 1:
        return names[0]
    if len(labels) > 1 or len(names) > 1:
        options = ", ".join(str(item.get("label", ""))
                            for item in (labels or names))
        raise CommandError(
            f"More than one browser is called \"{text}\": {options}.")
    options = ", ".join(str(item.get("label", "")) for item in choices)
    raise CommandError(
        f"There is no installed browser called \"{text}\". "
        f"Choose one of: {options}.")


def profile_names(token):
    """The profile names a project may select, with Default available."""
    from webstudio.browser import profiles as browser_profiles
    names = [record["name"]
             for record in browser_profiles.list_library_profiles(token)]
    if browser_profiles.DEFAULT_PROFILE not in names:
        names.insert(0, browser_profiles.DEFAULT_PROFILE)
    return names


def resolve_profile(value, token):
    """A profile name for that browser token, spelled as the library has it."""
    text = str(value or "").strip()
    if not text:
        raise CommandError("Name a browser profile to select.")
    names = profile_names(token)
    for name in names:
        if name.lower() == text.lower():
            return name
    raise CommandError(
        f"There is no profile called \"{text}\" for this browser. "
        f"Choose one of: {', '.join(names)}.")


def browser_token_for_config(config):
    """The profile-library token of a project configuration."""
    from webstudio.browser import profiles as browser_profiles
    config = config if isinstance(config, dict) else {}
    return browser_profiles.browser_token(
        config.get("browser"), config.get("browser_type"))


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


def encode_value(value):
    """A Python variable value as the text written after ``value=``."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return "" if value is None else str(value)


def _variable_line(*pieces):
    return SEPARATOR.join(escape_piece(piece) for piece in pieces)


def variable_add_command(name, type_name, value=None, parent=None, path=None):
    """The command line that makes a variable or a container item.

    A path is the preferred form: ``cfg.email`` adds a key, ``items[]``
    appends to a list, and ``name`` adds a top-level variable.  The
    name/parent form is kept for older callers.
    """
    if path is not None:
        pieces = ["variables", "add", f"path={path}",
                  f"type={type_name}", f"value={encode_value(value)}"]
    else:
        pieces = ["variables", "add", f"name={name}",
                  f"type={type_name}", f"value={encode_value(value)}"]
        if parent:
            pieces.append(f"parent={parent}")
    return _variable_line(*pieces)


def variable_edit_command(reference, value, rename=None):
    """The command line that changes a variable's value or name."""
    pieces = ["variables", "edit", str(reference),
              f"value={encode_value(value)}"]
    if rename is not None:
        pieces.append(f"rename={rename}")
    return _variable_line(*pieces)


def variable_delete_command(reference):
    """The command line that takes a variable or item out."""
    return _variable_line("variables", "delete", str(reference))


def variable_move_command(reference, target, place="above"):
    """The command line that moves a variable beside another one."""
    verb = "move_under" if str(place).lower() == "under" else "move_above"
    return _variable_line("variables", verb, str(reference), str(target))


def variable_parent_command(reference, parent):
    """The command line that puts a variable inside a container."""
    return _variable_line("variables", "parent", str(reference), str(parent))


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
    if project is not None and _project_is_locked(project):
        return False
    name = canonical_action_name(provided.get("action"))
    if get_spec(name) is None:
        return False

    settings = _settings_of(command, provided)
    settings, placement = split_action_placement(settings)
    if placement:
        if project is None:
            return False
        try:
            action_placement_target(project.actions, placement)
        except CommandError:
            return False

    action = action_with_settings(
        project, {"name": name}, settings)
    return not validate_action(
        action, variables=getattr(project, "variables", None))


def _check_action_edit(provided, project, command):
    """Whether the action, changed as the line says, could run."""
    if project is None or _project_is_locked(project):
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
    if project is None or _project_is_locked(project):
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


def _check_action_move(provided, project, command):
    """Whether the action can go above or under the one that was named."""
    if project is None or _project_is_locked(project):
        return False
    try:
        _path, action = action_path(project.actions,
                                    provided.get("action"))
        _target_path, target = action_path(project.actions,
                                           provided.get("target"))
    except CommandError:
        return False
    return action is not target and not holds(action, target)


def _check_action_unparent(provided, project, command):
    """Whether the action sits inside another one."""
    if project is None or _project_is_locked(project):
        return False
    try:
        path, _action = action_path(project.actions, provided.get("action"))
    except CommandError:
        return False
    return len(path) >= 2


def _check_action_delete(provided, project, command):
    """Whether the action to delete is still in the workflow."""
    if project is None or _project_is_locked(project):
        return False
    try:
        action_path(project.actions, provided.get("action"))
    except CommandError:
        return False
    return True


def _check_action_move_count(provided, project, command):
    """Whether an up/down move stays inside the action's list."""
    if project is None or _project_is_locked(project):
        return False
    try:
        path, _action = action_path(project.actions,
                                    provided.get("action"))
    except CommandError:
        return False
    try:
        count = int(str(provided.get("count") or "1").strip())
    except (TypeError, ValueError):
        return False
    if count < 1:
        return False
    direction = 1 if str(command.get("id", "")).endswith("down") else -1
    holding = action_list(project.actions, path)
    target = (path[-1] - 1) + direction * count
    return 0 <= target < len(holding)


def _project_is_locked(project):
    checker = getattr(project, "edits_locked", None)
    if callable(checker):
        return bool(checker())
    state = getattr(project, "project_locked", None)
    if state is None:
        state = getattr(project, "locked", False)
    return bool(state)


def _check_edit_undo(provided, project, command):
    """Whether there is a change to undo."""
    return bool(project is not None
                and not _project_is_locked(project)
                and getattr(project, "undo_stack", None))


def _check_edit_redo(provided, project, command):
    """Whether there is a change to redo."""
    return bool(project is not None
                and not _project_is_locked(project)
                and getattr(project, "redo_stack", None))


def _check_edit_copy(provided, project, command):
    """Whether the action to copy is in the workflow."""
    if project is None:
        return False
    try:
        action_path(project.actions, provided.get("action"))
    except CommandError:
        return False
    return True


def _check_edit_paste(provided, project, command):
    """Whether the clipboard can be pasted at the named (or default) place."""
    if (project is None or _project_is_locked(project)
            or not isinstance(
                getattr(project, "clipboard_action", None), dict)):
        return False

    settings = _settings_of(command, provided)
    if not settings:
        return True
    if set(settings) not in ({"parent"}, {"under"}, {"above"}):
        return False
    if not str(next(iter(settings.values())) or "").strip():
        return False
    try:
        action_placement_target(project.actions, settings)
    except CommandError:
        return False
    return True


def _check_variable_add(provided, project, command):
    """Whether the variable described by the line can be made."""
    if project is not None and _project_is_locked(project):
        return False
    type_name = variable_module.base_type(provided.get("type"))
    if type_name not in variable_module.BY_NAME:
        return False

    target = str(provided.get("path") or provided.get("name") or "").strip()
    if not target:
        return False

    value = str(provided.get("value") or "")
    if variable_module.needs_value(type_name):
        if "value" not in provided:
            return False
        if not variable_module.parses(type_name, value):
            return False
    elif value.strip() and not variable_module.parses(type_name, value):
        return False

    if project is None:
        return False

    target_from_name = provided.get("_alias_path") == "name"
    parent_ref = str(provided.get("parent") or "").strip()
    if parent_ref:
        # The older name + parent form.  A path line must not also name a
        # parent; the handler refuses that, and the check keeps it from
        # looking runnable.
        if not target_from_name:
            return False
        try:
            _parent, _key, container = find_variable(
                project.variables, parent_ref)
        except CommandError:
            return False
        if isinstance(container, dict):
            name = variable_module.normalize_name(target)
            if variable_module.name_problem(name) or name in container:
                return False
            return True
        return isinstance(container, list)

    if target_from_name:
        name = variable_module.normalize_name(target)
        if variable_module.name_problem(name):
            return False
        if name in project.variables:
            return False
        return True

    try:
        variable_add_target(project.variables, target)
    except CommandError:
        return False
    return True


def _check_variable_edit(provided, project, command):
    """Whether the new value fits the variable it is meant for."""
    if project is None or _project_is_locked(project):
        return False
    name = str(provided.get("name") or "").strip()
    value = str(provided.get("value") or "")
    if not name:
        return False
    try:
        parent, key, old_value = find_variable(project.variables, name)
    except CommandError:
        return False
    if not variable_module.parses_like(value, old_value):
        return False
    rename = str(provided.get("rename") or "").strip()
    if rename:
        new_name = variable_module.normalize_name(rename)
        if variable_module.name_problem(new_name):
            return False
        if isinstance(parent, list):
            if str(new_name) != str(key):
                return False
        elif new_name != key and new_name in parent:
            return False
    return True


def _check_variable_move(provided, project, command):
    """Whether the variable can go above or under the one that was named."""
    if project is None or _project_is_locked(project):
        return False
    try:
        parent, key, value = find_variable(
            project.variables, provided.get("name"))
        target_parent, target_key, target = find_variable(
            project.variables, provided.get("target"))
    except CommandError:
        return False
    if parent is target_parent and key == target_key:
        return False
    if isinstance(value, (dict, list)):
        return not variable_module.holds_value(value, target)
    return True


def _check_variable_parent(provided, project, command):
    """Whether the variable can go inside the one that was named."""
    if project is None or _project_is_locked(project):
        return False
    try:
        parent, key, value = find_variable(project.variables,
                                           provided.get("name"))
        holder, _holder_key, holder_value = find_variable(
            project.variables, provided.get("parent"))
    except CommandError:
        return False
    if not isinstance(holder_value, (dict, list)):
        return False
    if variable_module.holds_value(value, holder_value):
        return False
    if isinstance(holder_value, list):
        return True
    return holder is parent or key not in holder_value


def _check_variable_unparent(provided, project, command):
    """Whether the variable sits inside another one, and can come out."""
    if project is None or _project_is_locked(project):
        return False
    try:
        parent, key, _value = find_variable(project.variables,
                                            provided.get("name"))
    except CommandError:
        return False
    return parent is not project.variables and key not in project.variables


def _check_variable_delete(provided, project, command):
    """Whether the variable to delete is still in the project."""
    if project is None or _project_is_locked(project):
        return False
    try:
        find_variable(project.variables, provided.get("name"))
    except CommandError:
        return False
    return True


def _check_variable_move_count(provided, project, command):
    """Whether an up/down move stays inside the variable's container."""
    if project is None or _project_is_locked(project):
        return False
    try:
        parent, key, _value = find_variable(project.variables,
                                            provided.get("name"))
    except CommandError:
        return False
    try:
        count = int(str(provided.get("count") or "1").strip())
    except (TypeError, ValueError):
        return False
    if count < 1:
        return False
    keys = (list(parent.keys()) if isinstance(parent, dict)
            else list(range(len(parent))))
    try:
        index = keys.index(key)
    except ValueError:
        return False
    direction = 1 if str(command.get("id", "")).endswith("down") else -1
    target = index + direction * count
    return 0 <= target < len(keys)


def _check_project_settings(provided, project, command):
    """Whether the settings written on the line are ones it can apply."""
    if project is None:
        return False

    settings = _settings_of(command, provided)
    if not settings:
        return False
    for key, value in settings.items():
        if key not in PROJECT_SETTING_KEYS:
            return False
        if key == "lock":
            if not variable_module.parses("boolean", value):
                return False
        elif not str(value or "").strip():
            return False

    keys = set(settings)
    if _project_is_locked(project) and keys != {"lock"}:
        return False

    if "project_name" in settings:
        name = strip_project_extension(str(settings["project_name"]).strip())
        if not is_safe_project_name(name):
            return False
        path = str(getattr(project, "state_file_path", "") or "")
        if path:
            target = os.path.join(os.path.dirname(path) or ".",
                                  f"{name}.webstudio")
            if (os.path.abspath(target) != os.path.abspath(path)
                    and os.path.exists(target)):
                return False

    if ("verbose_logging" in settings
            and not variable_module.parses("boolean",
                                           settings["verbose_logging"])):
        return False
    if ("default_selector" in settings
            and canonical_selector(settings["default_selector"]) is None):
        return False

    if "browser" in settings:
        try:
            browser = resolve_browser(settings["browser"])
        except CommandError:
            return False
        token = browser_token_for_config({
            "browser": browser.get("name"),
            "browser_type": browser.get("type"),
        })
    else:
        token = browser_token_for_config(
            getattr(project, "webdriver_config", None))
    if "profile" in settings:
        try:
            resolve_profile(settings["profile"], token)
        except CommandError:
            return False
    return True


CHECKS = {
    "action.add": _check_action_add,
    "action.edit": _check_action_edit,
    "action.delete": _check_action_delete,
    "action.move": _check_action_move,
    "action.move_count": _check_action_move_count,
    "action.parent": _check_action_parent,
    "action.unparent": _check_action_unparent,
    "variable.add": _check_variable_add,
    "variable.edit": _check_variable_edit,
    "variable.delete": _check_variable_delete,
    "variable.move": _check_variable_move,
    "variable.move_count": _check_variable_move_count,
    "variable.parent": _check_variable_parent,
    "variable.unparent": _check_variable_unparent,
    "edit.undo": _check_edit_undo,
    "edit.redo": _check_edit_redo,
    "edit.copy": _check_edit_copy,
    "edit.paste": _check_edit_paste,
    "settings.set": _check_project_settings,
}


def is_complete(command, tail, project=None):
    """Whether a command line says everything the command needs.

    ``project`` is the window (or anything with ``actions`` and
    ``variables``); it lets a check look at what a change would become.
    """
    if project is not None and getattr(project, "is_running", False):
        return False
    steps = command_steps(command)
    provided = {}
    if not steps:
        if split_arguments(tail):
            return False
    else:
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
            if key not in provided:
                return False
            if (not step.get("allow_empty")
                    and not str(provided.get(key) or "").strip()):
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


def split_action_placement(settings):
    """Separate action settings from parent=/under=/above= placement keys."""
    values = dict(settings or {})
    placement = {}
    for key in ACTION_PLACEMENT_KEYS:
        if key in values:
            placement[key] = values.pop(key)
    return values, placement


def action_placement_target(actions, placement):
    """Where an added or pasted action goes.

    ``parent`` returns ``("parent", block)`` so the caller can append to the
    block's children.  ``above`` and ``under`` return
    ``("sibling", destination, index)`` for the target's own list.
    """
    if len(placement or {}) != 1:
        raise CommandError(
            "Use only one of parent=, under= or above=.")
    kind, reference = next(iter(placement.items()))
    if kind not in ACTION_PLACEMENT_KEYS:
        raise CommandError(
            f"\"{kind}\" is not a placement. Use parent=, under= or above=.")
    if not str(reference or "").strip():
        raise CommandError(f"Give {kind}= an action id.")

    path, target = action_path(actions, reference)
    if kind == "parent":
        if not is_block_action(target):
            raise CommandError(
                f"{reference} is not a block, so it cannot hold actions.")
        return "parent", target

    destination = action_list(actions, path)
    index = path[-1] - 1
    if kind == "under":
        index += 1
    return "sibling", destination, index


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
    ``parent.child`` for one inside a dictionary, ``items[0]`` for a list
    item).  A short name that is held inside a dictionary is found as well,
    as long as there is only one of it.

    Returns ``(parent, key, value)``: the container that holds it, the key
    or index it is held under, and its value.  Raises
    :class:`CommandError` when there is no such variable.
    """
    reference = str(reference or "").strip().lstrip("@")
    if not reference:
        raise CommandError("No variable was named.")

    # A legacy name may itself hold a dot; keep it addressable whole.
    if isinstance(variables, dict) and reference in variables:
        return variables, reference, variables[reference]

    segments = variable_module.path_parts(reference)
    parent = variables
    for segment in segments[:-1]:
        try:
            if isinstance(parent, dict):
                parent = parent[segment]
            elif isinstance(parent, list):
                parent = parent[int(segment)]
            else:
                parent = None
                break
        except (IndexError, KeyError, TypeError, ValueError):
            parent = None
            break

    key = segments[-1] if segments else ""
    if isinstance(parent, dict) and key in parent:
        return parent, key, parent[key]
    if isinstance(parent, list):
        try:
            index = int(key)
        except (TypeError, ValueError):
            index = -1
        if 0 <= index < len(parent):
            return parent, index, parent[index]

    # A short name may be of a variable that is held inside a dictionary.  A
    # path, though, must resolve exactly: guessing its tail could change the
    # wrong variable after a container was moved or deleted.
    if "." not in reference and "[" not in reference:
        found = _search_variable(variables, str(key), [])
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            raise CommandError(
                f"There are several variables called \"{key}\".")
    raise CommandError(f"There is no variable called \"{reference}\".")


def variable_add_target(variables, reference):
    """Where a path-addressed add puts its new value.

    Returns ``(container, key, is_list, container_parts)``.  The container
    must already exist and be a dictionary or a list; a list key is the
    insertion position.  Raises :class:`CommandError` when the path cannot
    name a new item.
    """
    try:
        parts, key, append = variable_module.creation_target(reference)
    except variable_module.VariableError as exc:
        raise CommandError(str(exc)) from exc
    if parts:
        _parent, _key, container = find_variable(
            variables, variable_module.format_path(parts))
    else:
        container = variables

    if isinstance(container, dict):
        if append:
            raise CommandError(
                "A dictionary needs a key, not a list append.")
        if key is None or isinstance(key, bool):
            raise CommandError("A dictionary item needs a key.")
        if isinstance(key, int):
            key = str(key)
        if not isinstance(key, str) or not key.strip():
            raise CommandError("A dictionary item needs a key.")
        if not parts:
            key = variable_module.normalize_name(key)
            problem = variable_module.name_problem(key)
            if problem:
                raise CommandError(problem)
        if key in container:
            raise CommandError(
                f"\"{variable_module.format_path(parts + [key])}\" "
                "already exists.")
        return container, key, False, parts

    if isinstance(container, list):
        if append:
            index = len(container)
        else:
            if isinstance(key, bool) or not isinstance(key, int):
                raise CommandError(
                    "A list item is addressed by its position.")
            index = key
            if index < 0 or index > len(container):
                raise CommandError(
                    f"The list has no place {index} to add an item.")
        return container, index, True, parts

    where = variable_module.format_path(parts) or "the project"
    raise CommandError(f"\"{where}\" cannot hold other variables.")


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
