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

import ast
import json
import re
from dataclasses import dataclass
from typing import Any, Callable


class VariableError(ValueError):
    """A typed value that does not fit the type it is meant for."""


class VariableList(list):
    """A list that remembers the original names of items moved into it.

    A list item is addressed by its position, so its name would otherwise be
    lost when a variable is moved in or out.  ``item_names`` runs parallel to
    the items, with ``None`` for items that never had a name.
    """

    def __init__(self, iterable=(), item_names=None):
        super().__init__(iterable)
        self.item_names = _clean_names(item_names, len(self))

    def append(self, value, name=None):
        super().append(value)
        self.item_names.append(name)

    def insert(self, index, value, name=None):
        position = index
        if position < 0:
            position = max(0, len(self) + position)
        else:
            position = min(position, len(self))
        super().insert(index, value)
        self.item_names.insert(position, name)

    def extend(self, values, names=None):
        values = list(values)
        super().extend(values)
        if names is None:
            self.item_names.extend([None] * len(values))
        else:
            self.item_names.extend(_clean_names(names, len(values)))

    def pop(self, index=-1):
        value = super().pop(index)
        self.item_names.pop(index)
        return value

    def remove(self, value):
        self.pop(self.index(value))

    def clear(self):
        super().clear()
        self.item_names.clear()

    def __delitem__(self, key):
        super().__delitem__(key)
        del self.item_names[key]

    def __setitem__(self, key, value):
        if not isinstance(key, slice):
            super().__setitem__(key, value)
            return

        replaced = list(range(*key.indices(len(self))))
        super().__setitem__(key, value)
        if key.step in (None, 1):
            # A normal slice changes the number of items; the new ones have
            # no remembered name.
            self.item_names[key] = [None] * len(value)
        else:
            for index in replaced:
                self.item_names[index] = None

    def __iadd__(self, values):
        self.extend(values)
        return self

    def __imul__(self, count):
        super().__imul__(count)
        self.item_names *= count
        return self

    def copy(self):
        return VariableList(self, list(self.item_names))

    def __deepcopy__(self, memo):
        import copy as _copy
        clone = VariableList()
        memo[id(self)] = clone
        clone.extend(_copy.deepcopy(list(self), memo))
        clone.item_names = _copy.deepcopy(list(self.item_names), memo)
        return clone


def _clean_names(names, length):
    """A name for every item, with ``None`` where nothing is remembered."""
    if not isinstance(names, (list, tuple)):
        names = []
    result = []
    for name in list(names)[:length]:
        result.append(str(name) if isinstance(name, str) and name else None)
    result.extend([None] * (length - len(result)))
    return result


# --------------------------------------------------------------------------- #
# Reading a typed value
# --------------------------------------------------------------------------- #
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
    kind = BY_NAME.get(base_type(type_name))
    return bool(kind.needs_value) if kind is not None else True


def empty_value(type_name):
    """The value a variable of that type starts with."""
    kind = BY_NAME.get(base_type(type_name))
    if kind is None:
        return ""
    return as_variable_lists(kind.empty)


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


def _closing_bracket(text, start):
    """The ``]`` that closes a subscript, respecting a quoted key."""
    quote = None
    escaped = False
    for index in range(start + 1, len(text)):
        character = text[index]
        if escaped:
            escaped = False
        elif character == "\\":
            escaped = True
        elif quote is not None:
            if character == quote:
                quote = None
        elif character in ("'", '"'):
            quote = character
        elif character == "]":
            return index
    return -1


def path_parts(reference):
    """The container keys a variable path names.

    ``parent.child``, ``items[0]`` and ``items[0].name`` all work, so a
    list item and a legacy dotted name can both be written.
    """
    text = str(reference or "").strip().lstrip("@")
    parts = []
    buffer = []
    index = 0

    def flush():
        if buffer:
            parts.append("".join(buffer))
            buffer.clear()

    while index < len(text):
        character = text[index]
        if character == ".":
            flush()
            index += 1
        elif character == "[":
            flush()
            end = _closing_bracket(text, index)
            if end < 0:
                parts.append(text[index + 1:].strip())
                break
            raw = text[index + 1:end].strip()
            try:
                parts.append(ast.literal_eval(raw))
            except (SyntaxError, ValueError):
                parts.append(raw.strip("'\""))
            index = end + 1
        else:
            buffer.append(character)
            index += 1
    flush()
    return parts


def format_path(parts):
    """Write path parts in the command language's variable spelling."""
    text = ""
    for part in parts or []:
        if isinstance(part, int):
            text += f"[{part}]"
        elif not text:
            text = str(part)
        elif str(part).isidentifier():
            text += f".{part}"
        else:
            text += f"[{str(part)!r}]"
    return text


def as_variable_lists(value, item_names=None):
    """Make every list in a value a :class:`VariableList`.

    Project files store lists as plain JSON arrays, so their remembered
    names live in a side map keyed by path.  A list already in memory keeps
    the names it carries.
    """
    names_by_path = item_names if isinstance(item_names, dict) else {}

    def convert(node, parts):
        if isinstance(node, dict):
            return {key: convert(child, parts + [key])
                    for key, child in node.items()}
        if isinstance(node, list):
            children = [convert(child, parts + [index])
                        for index, child in enumerate(node)]
            remembered = names_by_path.get(format_path(parts))
            if remembered is None:
                remembered = getattr(node, "item_names", None)
            return VariableList(children, remembered)
        return node

    return convert(value, [])


def list_names(value):
    """The remembered list-item names, keyed by list path.

    Only lists with at least one remembered name are included, so ordinary
    lists do not add noise to a project file.
    """
    found = {}

    def visit(node, parts):
        if isinstance(node, dict):
            for key, child in node.items():
                visit(child, parts + [key])
        elif isinstance(node, list):
            names = _clean_names(getattr(node, "item_names", None), len(node))
            if any(name is not None for name in names):
                found[format_path(parts)] = names
            for index, child in enumerate(node):
                visit(child, parts + [index])

    visit(value, [])
    return found


def list_item_name(container, index):
    """The name remembered for one list item, or ``None``."""
    names = getattr(container, "item_names", None)
    if not isinstance(names, list):
        return None
    if index < 0:
        index += len(container)
    if 0 <= index < len(names):
        return names[index]
    return None


def insert_list_item(container, index, value, name=None):
    """Insert into a list, keeping the remembered names aligned."""
    if isinstance(container, VariableList):
        container.insert(index, value, name)
    else:
        container.insert(index, value)


def append_list_item(container, value, name=None):
    """Append to a list, keeping the remembered names aligned."""
    if isinstance(container, VariableList):
        container.append(value, name)
    else:
        container.append(value)


def pop_list_item(container, index=-1):
    """Remove a list item and return ``(value, remembered name)``."""
    name = list_item_name(container, index)
    return container.pop(index), name


def creation_target(reference):
    """The container and key a path names for a new value.

    ``cfg.email`` names the key ``email`` in ``cfg``.  ``items[]`` names
    the end of ``items``; ``items[0]`` names the position before the first
    item.  Returns ``(container_parts, key, append)``.  ``key`` is ``None``
    for an append.
    """
    text = str(reference or "").strip().lstrip("@")
    if not text:
        raise VariableError("No variable path was given.")

    append = text.endswith("[]")
    if append:
        text = text[:-2].strip()
        if not text:
            raise VariableError("A list path needs a list before \"[]\".")

    parts = path_parts(text)
    if not parts:
        raise VariableError("No variable path was given.")
    if append:
        return parts, None, True
    return parts[:-1], parts[-1], False


def path_to(container, target, prefix=None):
    """The path parts that lead to a container, by identity."""
    prefix = [] if prefix is None else prefix
    if container is target:
        return list(prefix)
    if isinstance(container, dict):
        items = container.items()
    elif isinstance(container, list):
        items = enumerate(container)
    else:
        return None
    for key, value in items:
        if isinstance(value, (dict, list)):
            found = path_to(value, target, prefix + [key])
            if found is not None:
                return found
    return None


def walk(container, prefix=""):
    """Every variable inside a container, named by its path."""
    def visit(value, parts):
        if isinstance(value, dict):
            items = value.items()
        elif isinstance(value, list):
            items = enumerate(value)
        else:
            return
        for key, child in items:
            child_parts = parts + [key]
            yield format_path(child_parts), child
            if isinstance(child, (dict, list)):
                yield from visit(child, child_parts)

    start = path_parts(prefix) if prefix else []
    yield from visit(container, start)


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
