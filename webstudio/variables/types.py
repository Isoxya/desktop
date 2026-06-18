# -*- coding: utf-8 -*-
"""Variable kinds: what a variable holds and how text becomes that value."""

import ast
import json
from dataclasses import dataclass
from typing import Any, Callable

from webstudio.variables.errors import VariableError

def _parse_text(text):
    return str(text or "")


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


def _container_from_json(text, wanted, label):
    text = str(text or "").strip()
    if not text:
        return wanted()
    try:
        value = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise VariableError(f'"{text}" is not a {label}.') from exc
    if not isinstance(value, wanted):
        raise VariableError(f'"{text}" is not a {label}.')
    from webstudio.variables.containers import as_variable_lists

    return as_variable_lists(value)


def _parse_dictionary(text):
    return _container_from_json(text, dict, "dictionary")


def _parse_list(text):
    return _container_from_json(text, list, "list")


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

# The variables editor also offers files and folders.  They are stored as
# strings, but the choice says how the path was picked, so the command
# language must accept those words as well.
FILE_TYPE_NAMES = ("file", "folder")
COMMAND_TYPE_NAMES = TYPE_NAMES + FILE_TYPE_NAMES
# The variables editor offers these in one menu.  Number is last so the
# older file/folder positions stay where callers already expect them.
FILE_TYPE_MENU = ("string", "integer", "boolean", "list", "dictionary",
                  "file", "folder", "float")
TYPE_MENU_LABELS = ("String", "Int", "Boolean", "List", "Dictionary",
                    "File", "Folder", "Number")


def type_names(provided=None):
    """The names of the types, in the order they are offered."""
    return list(COMMAND_TYPE_NAMES)


def base_type(type_name):
    """The stored kind behind a type word (``file`` is stored as text)."""
    name = str(type_name or "").strip().lower()
    return "string" if name in FILE_TYPE_NAMES else name


def type_from_menu(index):
    """The type word for a position in the variables editor's menu."""
    try:
        position = int(index)
    except (TypeError, ValueError):
        return "string"
    if 0 <= position < len(FILE_TYPE_MENU):
        return FILE_TYPE_MENU[position]
    return "string"


def value_choices_for(type_name):
    """The few words a value of a type may take."""
    kind = BY_NAME.get(base_type(type_name))
    return list(kind.choices) if kind is not None else []


def value_choices(provided=None):
    """The few words a value may take, given the type already chosen."""
    return value_choices_for(str((provided or {}).get("type") or ""))


def parse_value(type_name, text):
    """Make the value of a type from what was typed.

    Raises :class:`VariableError` when the text does not fit the type.
    """
    kind = BY_NAME.get(base_type(type_name))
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
    if isinstance(old_value, dict):
        return _container_from_json(text, dict, "dictionary")
    if isinstance(old_value, list):
        return _container_from_json(text, list, "list")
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


def describe(value):
    """What a value holds, in a few words."""
    if isinstance(value, dict):
        return f"a dictionary of {len(value)}"
    if isinstance(value, list):
        return f"a list of {len(value)}"
    text = str(value)
    return text if len(text) <= 40 else text[:37] + "..."
