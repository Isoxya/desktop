# -*- coding: utf-8 -*-
r"""The command language: splitting a line and reading its arguments.

A command is a line of text::

    actions\add\Press_Element\locator_strategy=CSS Selector\locator_value=.price

The first part says what is worked on (``actions``, ``variables``, ``edit``
or ``settings``), the second what is to be done to it, and the rest are the
arguments.  A backslash separates one argument from the next; two backslashes
stand for one, so an argument may hold the separator itself.  An argument
that holds an equals sign is a key and a value; the others are plain words.
"""

import difflib

from isoxya import variables as variable_module
from isoxya.actions.registry import ACTION_CATALOG, subscribe
from isoxya.command_engine.definitions import (
    COMMANDS, KINDS, command_steps, find_command,
)

# What separates one argument of a command line from the next.  A backslash
# is not part of a URL or a Linux path, and -- unlike a space -- is never an
# ordinary character of a value.
SEPARATOR = "\\"

# The names of the actions that can be added.
ACTION_NAMES = [name for group in ACTION_CATALOG.values() for name, _ in group]


def _refresh_action_names():
    """Follow extensions that add or take away actions."""
    ACTION_NAMES[:] = [
        name for group in ACTION_CATALOG.values() for name, _ in group]


subscribe(_refresh_action_names)


class CommandError(Exception):
    """A command line that cannot be carried out."""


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
    known_names = list(ACTION_NAMES)
    for name in sorted(known_names, key=len, reverse=True):
        if lowered.startswith(name.lower()):
            return (canonical_action_name(name),
                    text[len(name):].lstrip(SEPARATOR))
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
        nearest = difflib.get_close_matches(
            head.strip().lower(), sorted(KINDS), n=1, cutoff=0.6)
        hint = f" Did you mean \"{nearest[0]}\"?" if nearest else ""
        raise CommandError(
            f"\"{head.strip()}\" is not something the palette can work on."
            f"{hint}")

    verb, _, rest = tail.partition(SEPARATOR)
    command_id = f"{kind}/{verb.strip().lower()}"
    command = find_command(command_id)
    if command is None:
        candidates = [
            item["id"] for item in COMMANDS
            if item["id"].startswith(kind + "/")
        ]
        nearest = difflib.get_close_matches(
            command_id, candidates, n=1, cutoff=0.6)
        hint = ""
        if nearest:
            hint = (
                " Did you mean "
                f"\"{nearest[0].replace('/', SEPARATOR)}\"?")
        raise CommandError(
            f"There is no command called \"{command_id}\".{hint}")

    return command, rest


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
