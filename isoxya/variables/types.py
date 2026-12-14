# -*- coding: utf-8 -*-
"""Variable kinds: what a variable holds and how text becomes that value."""

import json
import os
from dataclasses import dataclass
from typing import Any, Callable

from isoxya.secrets.values import SecretRef, SecretStr
from isoxya.variables.errors import VariableError
from isoxya.variables.file_value import FileValue, file_from_path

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
        raise VariableError(f'"{text}" is not a whole number.') from exc


def _parse_float(text):
    text = str(text or "").strip()
    try:
        return float(text)
    except (ValueError, TypeError) as exc:
        raise VariableError(f'"{text}" is not a decimal number.') from exc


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
    from isoxya.variables.containers import as_variable_lists

    return as_variable_lists(value)


def _parse_dictionary(text):
    return _container_from_json(text, dict, "dictionary")


def _parse_list(text):
    return _container_from_json(text, list, "list")


def _parse_secret(text):
    """A secret variable stores a key, never the secret itself."""
    if isinstance(text, (SecretRef, SecretStr)):
        return SecretRef(text.key, getattr(text, "label", ""))
    key = str(text or "").strip()
    if not key:
        raise VariableError("A secret variable needs a secret name.")
    return SecretRef(key)


def _parse_file(text):
    """A file value is supplied by a picker, action, or disk boundary."""
    if isinstance(text, FileValue):
        return text
    text = str(text or "").strip()
    if not text:
        raise VariableError("Choose a file for this variable.")
    try:
        return file_from_path(text, os.path.basename(text))
    except (OSError, ValueError) as exc:
        raise VariableError(f'"{text}" is not a readable file.') from exc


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
    VariableType("float", "Decimal number", (float,), 0.0, (), True,
                 _parse_float),
    VariableType("boolean", "True or false", (bool,), False,
                 ("true", "false"), True, _parse_boolean),
    VariableType("dictionary", "Dictionary", (dict,), {}, (), False,
                 _parse_dictionary),
    VariableType("list", "List", (list,), [], (), False, _parse_list),
    VariableType("secret", "Secret", (SecretRef, SecretStr), None, (), True,
                 _parse_secret),
)

FILE_TYPE = VariableType("file", "File", (FileValue,), None, (), True,
                         _parse_file)
BY_NAME = {kind.name: kind for kind in VARIABLE_TYPES}
BY_NAME[FILE_TYPE.name] = FILE_TYPE
TYPE_NAMES = tuple(kind.name for kind in VARIABLE_TYPES)

# Files are values, not a path-backed string kind.  Folders are ordinary
# dictionaries and no longer have a type of their own.
FILE_TYPE_NAMES = ("file",)
COMMAND_TYPE_NAMES = TYPE_NAMES + FILE_TYPE_NAMES
FILE_TYPE_MENU = ("string", "integer", "boolean", "list", "dictionary",
                  "file", "float", "secret")
TYPE_MENU_LABELS = ("String", "Whole number", "Boolean", "List",
                    "Dictionary", "File", "Decimal number", "Secret")


def type_names(provided=None):
    """The names of the types, in the order they are offered."""
    return list(COMMAND_TYPE_NAMES)


def base_type(type_name):
    """The stored kind behind a type word."""
    return str(type_name or "").strip().lower()


def type_from_menu(index):
    """The type word for a position in the variables editor's menu."""
    try:
        position = int(index)
    except (TypeError, ValueError):
        return "string"
    if 0 <= position < len(FILE_TYPE_MENU):
        return FILE_TYPE_MENU[position]
    return "string"


def menu_index(type_name):
    """The variables editor's menu position for a type word."""
    name = base_type(type_name)
    try:
        return FILE_TYPE_MENU.index(name)
    except ValueError:
        return 0


def menu_index_for_value(value):
    """The menu position matching an existing value."""
    if isinstance(value, FileValue):
        return menu_index("file")
    if isinstance(value, (SecretRef, SecretStr)):
        return menu_index("secret")
    if isinstance(value, bool):
        return menu_index("boolean")
    if isinstance(value, int):
        return menu_index("integer")
    if isinstance(value, float):
        return menu_index("float")
    if isinstance(value, dict):
        return menu_index("dictionary")
    if isinstance(value, list):
        return menu_index("list")
    return menu_index("string")


def menu_index_for_types(kinds):
    """The menu position for the first supported value class in ``kinds``.

    A variable destination that accepts only lists should create a list
    variable, not fall back to the first menu entry (String).  Empty or
    unknown restrictions keep the String default.
    """
    if not kinds:
        return menu_index("string")
    if not isinstance(kinds, tuple):
        try:
            kinds = tuple(kinds)
        except TypeError:
            kinds = (kinds,)
    for kind in kinds:
        if kind is bool:
            return menu_index("boolean")
        if kind is int:
            return menu_index("integer")
        if kind is float:
            return menu_index("float")
        if kind is str:
            return menu_index("string")
        if kind is dict:
            return menu_index("dictionary")
        if kind is list:
            return menu_index("list")
        if kind is FileValue:
            return menu_index("file")
        if kind in (SecretRef, SecretStr):
            return menu_index("secret")
    return menu_index("string")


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
    if isinstance(old_value, FileValue):
        raise VariableError(
            "A file value is replaced with the file picker, not typed text.")
    if isinstance(old_value, (SecretRef, SecretStr)):
        return _parse_secret(text)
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


_TYPE_CLASS_NAMES = (
    (SecretRef, "secret"), (SecretStr, "secret"), (FileValue, "file"),
    (bool, "boolean"), (int, "integer"), (float, "float"), (str, "string"),
    (dict, "dictionary"), (list, "list"),
)

FILE_TYPE_LABEL = "File"


def type_class_label(kind):
    """The menu label for a value class, for validation messages."""
    for candidate, name in _TYPE_CLASS_NAMES:
        if kind is candidate:
            if name == "file":
                return FILE_TYPE_LABEL
            return BY_NAME[name].label
    return getattr(kind, "__name__", str(kind))


def type_label(value):
    """The menu label for the kind of an existing value."""
    if isinstance(value, FileValue):
        return FILE_TYPE_LABEL
    if isinstance(value, (SecretRef, SecretStr)):
        return BY_NAME["secret"].label
    if isinstance(value, bool):
        return BY_NAME["boolean"].label
    if isinstance(value, int):
        return BY_NAME["integer"].label
    if isinstance(value, float):
        return BY_NAME["float"].label
    if isinstance(value, dict):
        return BY_NAME["dictionary"].label
    if isinstance(value, list):
        return BY_NAME["list"].label
    if isinstance(value, str):
        return BY_NAME["string"].label
    return type(value).__name__


def describe(value):
    """What a value holds, in a few words."""
    if isinstance(value, FileValue):
        return f"{value.name} ({value.size} bytes)"
    if isinstance(value, dict):
        return f"a dictionary of {len(value)}"
    if isinstance(value, list):
        return f"a list of {len(value)}"
    if isinstance(value, (SecretRef, SecretStr)):
        return "***"
    text = str(value)
    return text if len(text) <= 40 else text[:37] + "..."
