# -*- coding: utf-8 -*-
"""Pure rules for wiring variables into action settings.

Nothing here changes the project.  Each helper takes an action dictionary and
returns the new value of one setting; the command layer turns that value into
an ``actions/edit`` command.  Keeping the rules pure is what lets the graph,
the checks and the tests agree on what a wire means.
"""

from webstudio.actions.registry import get_spec
from webstudio.actions.runtime.values import split_set_assignment
from webstudio.graph.ports import ANY, BOOL, DICT, FILE, LIST, NUMBER, TEXT
from webstudio.graph.refs import scan_text
from webstudio.graph.rewire import (
    reference_text, replace_in_expression, replace_in_text,
)

TRANSIENT_PREFIX = "__value_"
# Compatibility spelling used by older callers and saved names.
HIDDEN_PREFIX = TRANSIENT_PREFIX
ASSIGNMENT_ACTIONS = frozenset(("Set_Variable", "Math_Operation"))

# A port kind maps to the Python types its variables hold.  An empty tuple is
# a wildcard: ANY ports and FILE ports do not constrain a destination here.
_KIND_TYPES = {
    TEXT: (str,),
    NUMBER: (int, float),
    BOOL: (bool,),
    DICT: (dict,),
    LIST: (list, tuple),
    FILE: (),
    ANY: (),
}


def _param(action, key):
    spec = get_spec(str(action.get("name") or ""))
    return spec.param(key) if spec is not None else None


def is_assignment(action, key):
    return (key == "assignment"
            and str(action.get("name") or "") in ASSIGNMENT_ACTIONS)


def accepted_types(action, key):
    """Python types a destination setting can use; empty means any."""
    param = _param(action, key)
    return tuple(getattr(param, "accepts", ()) or ())


def can_connect(source_kind, dest_action, dest_key):
    """Whether a source of ``source_kind`` may feed ``dest_action[dest_key]``."""
    accepted = accepted_types(dest_action, dest_key)
    if not accepted or source_kind in (ANY, ""):
        return True
    kinds = _KIND_TYPES.get(source_kind, ())
    if not kinds:
        return True
    return any(issubclass(kind, accepted) if isinstance(kind, type)
               else kind in accepted for kind in kinds)


def reference_root(text):
    """The root name of a single reference, or ''."""
    found = scan_text(str(text or ""))
    return found[0].root if found else ""


def insert_reference(action, key, name, role="read", path=()):
    """Value for ``key`` with ``name`` wired in as a read or a write."""
    text = reference_text(name, path)
    root = str(name or "").lstrip("@").split(".", 1)[0].split("[", 1)[0]
    current = str(action.get(key) or "")
    if is_assignment(action, key):
        pieces = split_set_assignment(current)
        if role == "write":
            if pieces is not None and pieces[0].strip():
                return pieces[0].strip() + " = " + pieces[1]
            return root + " = " + pieces[1] if pieces is not None else root
        if pieces is not None and pieces[0].strip():
            return pieces[0].strip() + " = " + text
        return root + " = " + text
    if role == "write":
        return text
    found = scan_text(current)
    if found:
        return replace_in_expression(current, found[0], text)
    # A literal is replaced, not appended: the wire now supplies the value.
    return text


def remove_reference(action, key, name):
    """Value for ``key`` with references to ``name`` removed."""
    current = str(action.get(key) or "")
    found = [item for item in scan_text(current) if item.root == name]
    if not found:
        # An output setting may name its variable without an @.
        if current.strip().lstrip("@") == name:
            return ""
        if "=" in current:
            left, right = current.split("=", 1)
            if left.strip().lstrip("@") == name:
                return ""
        return current
    if is_assignment(action, key):
        pieces = split_set_assignment(current)
        if pieces is not None:
            target, value = pieces
            values = [item for item in scan_text(value) if item.root == name]
            if values:
                cleaned = replace_in_expression(value, values[0], "").strip()
                return target.strip() + " = " + cleaned
            if any(item.root == name for item in scan_text(target)):
                return ""
    result = current
    for item in found:
        result = replace_in_text(result, item, "").strip()
    return result


def next_transient_name(actions):
    """An unused generated name for a direct action-to-action wire."""
    from webstudio.actions.tree import iter_actions
    used = set()
    for action in iter_actions(actions):
        for value in action.values():
            if not isinstance(value, str):
                continue
            used.update(item.root for item in scan_text(value)
                        if str(item.root).startswith(TRANSIENT_PREFIX))
            match = value.strip()
            if match.startswith(TRANSIENT_PREFIX):
                target = match.split("=", 1)[0].strip().lstrip("@")
                if target.startswith(TRANSIENT_PREFIX):
                    used.add(target.split(".", 1)[0].split("[", 1)[0])
    counter = 1
    while f"{TRANSIENT_PREFIX}{counter}" in used:
        counter += 1
    return f"{TRANSIENT_PREFIX}{counter}"


def next_hidden_name(actions):
    """Compatibility spelling for :func:`next_transient_name`."""
    return next_transient_name(actions)


__all__ = [
    "ANY", "HIDDEN_PREFIX", "TRANSIENT_PREFIX", "accepted_types",
    "can_connect", "insert_reference", "is_assignment", "next_hidden_name",
    "next_transient_name", "reference_root", "remove_reference",
]
