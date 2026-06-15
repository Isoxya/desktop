# -*- coding: utf-8 -*-
"""The kinds of value a project variable can hold.

A variable is a name and a Python value.  A name is an identifier, not a
sentence: whitespace in one becomes an underscore, so it can be written into
``@name`` references, conditions and code where a space would end it.  This
module is the single source of truth for that value: which types can be made,
how a typed line becomes a value, how a value is described, and where one sits
inside a container.

The command palette, the variable list and the dialog builder all read from
here, so none of them has to know what a "boolean" or a "dictionary" is.
"""

import json
import re
from dataclasses import dataclass
from typing import Any, Callable


class VariableError(ValueError):
    """A typed value that does not fit the type it is meant for."""


# --------------------------------------------------------------------------- #
# Reading a typed value
# --------------------------------------------------------------------------- #
def _read_container(text):
    """Text that reads like a JSON dictionary or list becomes one."""
    text = str(text or "")
    stripped = text.strip()
    if stripped[:1] in ("{", "["):
        try:
            value = json.loads(stripped)
        except (ValueError, TypeError):
            return text
        if isinstance(value, (dict, list)):
            return value
    return text


def _parse_text(text):
    return _read_container(text)


def _parse_integer(text):
    text = str(text or "").strip()
    try:
        if text.lower().startswith("0x"):
            return int(text, 16)
        if text.lower().startswith("0o"):
            return int(text, 8)
        if text.lower().startswith("0b"):
            return int(text, 2)
        return int(text)
    except (ValueError, TypeError) as exc:
        raise VariableError(f'"{text}" is not an integer.') from exc


def _parse_float(text):
    text = str(text or "").strip()
    try:
        return float(text)
    except (ValueError, TypeError) as exc:
        raise VariableError(f'"{text}" is not a number.') from exc


TRUE_WORDS = ("true", "1", "yes", "on")
FALSE_WORDS = ("false", "0", "no", "off")


def _parse_boolean(text):
    word = str(text or "").strip().lower()
    if word in TRUE_WORDS:
        return True
    if word in FALSE_WORDS:
        return False
    raise VariableError("A boolean must be true or false.")


def _parse_dictionary(text):
    return {}


def _parse_list(text):
    return []


# --------------------------------------------------------------------------- #
# The types
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class VariableType:
    """One kind of value a variable can hold."""

    name: str
    label: str
    # The Python types a value of this kind has.
    accepts: tuple = ()
    # The value made when nothing is typed.
    empty: Any = None
    # The words a value of this kind may take, when they are few.
    choices: tuple = ()
    # Whether a value has to be given when one is made.
    needs_value: bool = True
    parse: Callable[[Any], Any] | None = None


VARIABLE_TYPES = (
    VariableType("string", "Text", (str,), "", (), True, _parse_text),
    VariableType("integer", "Whole number", (int,), 0, (), True,
                 _parse_integer),
    VariableType("float", "Number", (float,), 0.0, (), True, _parse_float),
    VariableType("boolean", "True or false", (bool,), False,
                 ("true", "false"), True, _parse_boolean),
    VariableType("dictionary", "Dictionary", (dict,), {}, (), False,
                 _parse_dictionary),
    VariableType("list", "List", (list,), [], (), False, _parse_list),
)

BY_NAME = {kind.name: kind for kind in VARIABLE_TYPES}
TYPE_NAMES = tuple(kind.name for kind in VARIABLE_TYPES)


# --------------------------------------------------------------------------- #
# Reading and writing values
# --------------------------------------------------------------------------- #
def type_names(provided=None):
    """The names of the types, in the order they are offered."""
    return list(TYPE_NAMES)


def value_choices_for(type_name):
    """The few words a value of a type may take."""
    kind = BY_NAME.get(str(type_name or "").strip().lower())
    return list(kind.choices) if kind is not None else []


def value_choices(provided=None):
    """The few words a value may take, given the type already chosen."""
    return value_choices_for(str((provided or {}).get("type") or ""))


def parse_value(type_name, text):
    """Make the value of a type from what was typed.

    Raises :class:`VariableError` when the text does not fit the type.
    """
    kind = BY_NAME.get(str(type_name or "").strip().lower())
    if kind is None:
        raise VariableError(f"There is no variable type called \"{type_name}\".")
    if kind.parse is None:
        return str(text or "")
    return kind.parse(text)


def parse_like(text, old_value):
    """Make a value of the same kind as one that already exists."""
    if isinstance(old_value, bool):
        return _parse_boolean(text)
    if isinstance(old_value, int):
        return _parse_integer(text)
    if isinstance(old_value, float):
        return _parse_float(text)
    if isinstance(old_value, (dict, list)):
        return _read_container(text)
    return str(text or "")


def parses(type_name, text):
    """Whether the text can become a value of that type."""
    try:
        parse_value(type_name, text)
    except VariableError:
        return False
    return True


def parses_like(text, old_value):
    """Whether the text can become a value of the same kind as an old one."""
    try:
        parse_like(text, old_value)
    except VariableError:
        return False
    return True


_SPACES = re.compile(r"\s+")


def normalize_name(name):
    """The name a variable is stored under: spaces become underscores.

    A name is an identifier, not a sentence: it is written into ``@name``
    references, conditions and code, where a space would end the name.  A
    command line can carry a space inside a piece, but nothing that reads
    the name later can, so every run of spaces becomes a single ``_``.
    """
    return _SPACES.sub("_", str(name or "").strip())


def name_problem(name):
    """What is wrong with a new variable name, or an empty string.

    The name is read the way it is stored (see :func:`normalize_name`), so
    a name with spaces is accepted and becomes one with underscores.
    """
    text = normalize_name(name)
    if not text:
        return "No variable was named."
    if "/" in text or "." in text:
        return "A variable name cannot hold \".\" or \"/\"."
    if "\\" in text:
        return "A variable name cannot hold a backslash."
    return ""


def needs_value(type_name):
    """Whether a value has to be typed for that type."""
    kind = BY_NAME.get(str(type_name or "").strip().lower())
    return bool(kind.needs_value) if kind is not None else True


def empty_value(type_name):
    """The value a variable of that type starts with."""
    kind = BY_NAME.get(str(type_name or "").strip().lower())
    if kind is None:
        return ""
    empty = kind.empty
    return list(empty) if isinstance(empty, list) else (
        dict(empty) if isinstance(empty, dict) else empty)


# --------------------------------------------------------------------------- #
# Describing values and walking containers
# --------------------------------------------------------------------------- #
def describe(value):
    """What a value holds, in a few words."""
    if isinstance(value, dict):
        return f"a dictionary of {len(value)}"
    if isinstance(value, list):
        return f"a list of {len(value)}"
    text = str(value)
    return text if len(text) <= 40 else text[:37] + "..."


def walk(container, prefix=""):
    """Every variable inside a container, named by its dotted path."""
    if not isinstance(container, dict):
        return
    for key, value in container.items():
        name = f"{prefix}{key}"
        yield name, value
        if isinstance(value, dict):
            yield from walk(value, f"{name}.")


def holds_value(container, target):
    """Whether a value sits anywhere inside another one."""
    if container is target:
        return True
    if isinstance(container, dict):
        return any(holds_value(value, target)
                   for value in container.values())
    if isinstance(container, list):
        return any(holds_value(value, target) for value in container)
    return False
