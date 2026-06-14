# -*- coding: utf-8 -*-
"""Reading and writing the path inside an ``@variable`` reference."""

import ast
import re
from dataclasses import dataclass

from webstudio.variables.errors import VariableError

@dataclass(frozen=True)
class VariableRef:
    """A ``@reference`` written inside a subscript.

    The reference is resolved when the action runs, so ``@items[@i]`` uses
    the value of ``@i`` as the index.  A quoted subscript such as
    ``@data["@key"]`` is a literal key and never becomes a VariableRef.
    """

    expression: str

    def __repr__(self):
        return self.expression


def _closing_bracket(text, start):
    """The ``]`` that closes a subscript, respecting quotes and nesting."""
    quote = None
    escaped = False
    depth = 0
    for index in range(start, len(text)):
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
        elif character == "[":
            depth += 1
        elif character == "]":
            depth -= 1
            if depth == 0:
                return index
    return -1


def _bracket_part(raw, dynamic):
    raw = raw.strip()
    if dynamic and raw.startswith("@"):
        return VariableRef(raw)
    try:
        return ast.literal_eval(raw)
    except (SyntaxError, ValueError, TypeError):
        return raw.strip("'\"")


def _reference_parts(reference, dynamic):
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
                parts.append(_bracket_part(text[index + 1:], dynamic))
                break
            parts.append(_bracket_part(text[index + 1:end], dynamic))
            index = end + 1
        else:
            buffer.append(character)
            index += 1
    flush()
    return parts


def path_parts(reference):
    """The container keys a variable path names.

    ``parent.child``, ``items[0]`` and ``items[0].name`` all work, so a
    list item and a dotted variable name can both be written.  Folder
    variables use the same integer subscripts as lists.
    """
    return _reference_parts(reference, dynamic=False)


def reference_parts(reference):
    """Like :func:`path_parts`, but keep ``@name`` subscripts as references.

    ``@items[@i]`` becomes ``["items", VariableRef("@i")]`` so the index can
    be read when the action runs.  Quoted subscripts remain literal keys.
    """
    return _reference_parts(reference, dynamic=True)


_REFERENCE_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def reference_span(text, start=0):
    """Where the ``@reference`` beginning at ``text[start]`` ends.

    A name may be followed by dotted keys and bracketed subscripts.  The
    span includes nested references and quoted subscripts, so a prompt can
    replace ``@items[@i]`` as one value instead of stopping at the name.
    Returns ``start`` when there is no reference there.
    """
    text = str(text or "")
    if start >= len(text) or text[start] != "@":
        return start
    match = _REFERENCE_NAME_RE.match(text, start + 1)
    if not match:
        return start
    index = match.end()
    while index < len(text):
        if text[index] == ".":
            match = _REFERENCE_NAME_RE.match(text, index + 1)
            if not match:
                break
            index = match.end()
        elif text[index] == "[":
            end = _closing_bracket(text, index)
            if end < 0:
                break
            index = end + 1
        else:
            break
    return index


def format_path(parts):
    """Write path parts in the command language's variable spelling."""
    text = ""
    for part in parts or []:
        if isinstance(part, int):
            text += f"[{part}]"
        elif not text:
            text = str(part)
        elif str(part).isidentifier():
            text += f"[{part}]"
        else:
            text += f"[{str(part)!r}]"
    return text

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


def split_var_path(expr):
    """``"@data['a'][0]"``, ``"@data.a"`` and ``"@items[0].name"`` -> ``(base, keys)``.

    The path is read the same way the variable list and the command palette
    read it, so a selected container item can also be resolved at run time.
    """
    expr = str(expr).strip().lstrip("@")
    parts = path_parts(expr)
    if not parts:
        return "", []
    return str(parts[0]), list(parts[1:])
