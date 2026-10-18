# -*- coding: utf-8 -*-
"""Finding the variables a piece of text or an expression reads."""

from dataclasses import dataclass

from webstudio.variables.references import (
    VariableRef, reference_parts, reference_span,
)

DYNAMIC = "…"


@dataclass(frozen=True)
class Access:
    """One use of a variable: the whole value, or a part of it.

    ``path`` is what follows the variable's name: ``("name",)`` for
    ``@user.name`` and ``(0, "title")`` for ``@items[0].title``.  A subscript
    that is itself a variable (``@items[@i]``) is written as :data:`DYNAMIC`.
    """

    root: str
    path: tuple = ()
    param: str = ""

    @property
    def label(self):
        return path_label(self.root, self.path)

    @property
    def dynamic(self):
        return DYNAMIC in self.path

    def with_param(self, param):
        return Access(self.root, self.path, param)


def path_label(root, path):
    """``user.name``, ``items[0].title`` or ``items[…]``."""
    text = str(root)
    for part in path or ():
        if part == DYNAMIC:
            text += f"[{DYNAMIC}]"
        elif isinstance(part, int):
            text += f"[{part}]"
        else:
            part = str(part)
            plain = part.replace("_", "").isalnum()
            text += f".{part}" if plain else f'["{part}"]'
    return text


def parse_access(text, param=""):
    """The :class:`Access` an ``@reference`` or bare variable path names."""
    text = str(text or "").strip()
    if not text:
        return None
    try:
        parts = reference_parts(text)
    except Exception:
        return None
    if not parts or isinstance(parts[0], VariableRef):
        return None
    root = str(parts[0]).strip()
    if not root:
        return None
    path = tuple(DYNAMIC if isinstance(part, VariableRef) else part
                 for part in parts[1:])
    return Access(root, path, param)


def scan_text(text, param=""):
    """Every variable ``@reference`` written inside ``text``.

    A reference inside another one's subscript (``@items[@i]``) is reported
    too, because the action reads both.
    """
    found = []
    text = str(text or "")
    index = text.find("@")
    while index >= 0:
        end = reference_span(text, index)
        if end > index:
            reference = text[index:end]
            access = parse_access(reference, param)
            if access is not None:
                found.append(access)
            inner = reference[1:]
            if "@" in inner:
                found.extend(scan_text(inner, param))
            index = text.find("@", end)
        else:
            index = text.find("@", index + 1)
    return found


def scan_expression(text, param=""):
    """The variables an expression reads, using the real parser when it can."""
    text = str(text or "")
    if not text.strip():
        return []
    try:
        from webstudio.actions.runtime.expressions import parse_expression

        node = parse_expression(text)
    except Exception:
        return scan_text(text, param)
    found = []
    _collect(node, found, param)
    return found


def _collect(node, found, param):
    from webstudio.actions.runtime.expressions import nodes

    if isinstance(node, nodes.Reference):
        found.extend(scan_text(node.text, param))
    elif isinstance(node, nodes.Unary):
        _collect(node.operand, found, param)
    elif isinstance(node, nodes.Binary):
        _collect(node.left, found, param)
        _collect(node.right, found, param)
    elif isinstance(node, nodes.FunctionCall):
        for argument in node.arguments:
            _collect(argument, found, param)
