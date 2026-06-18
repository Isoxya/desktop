# -*- coding: utf-8 -*-
"""Resolving @references and reading/writing typed variable values."""

import copy
import os
import re

from webstudio.actions.runtime.logging import log_verbose
from webstudio.variables import VariableRef, reference_parts
from webstudio.variables.references import split_var_path
from webstudio.variables.tree import walk_path

_INT_RE = re.compile(r"^[+-]?\d+$")
_FLOAT_RE = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")


def is_quoted(s):
    return len(s) >= 2 and s[0] == s[-1] and s[0] in "'\""

def split_set_assignment(text):
    """Split ``target = value`` outside quoted text and list subscripts.

    A dictionary key may itself contain ``=`` (``@data["a=b"] = 1``), so
    splitting at the first ``=`` in the line would cut the target in half.
    """
    quote = None
    depth = 0
    for index, char in enumerate(text):
        if quote:
            if char == quote and (index == 0 or text[index - 1] != "\\"):
                quote = None
        elif char in ("'", '"'):
            quote = char
        elif char == "[":
            depth += 1
        elif char == "]":
            depth = max(0, depth - 1)
        elif char == "=" and depth == 0:
            return text[:index], text[index + 1:]
    return None

def to_int(value):
    if isinstance(value, int):
        return int(value)
    return int(float(str(value).strip()))

def destination(action, key, default):
    return str(action.get(key) or default).strip().lstrip("@")

def classify_expr(expr, runtime_vars):
    """'var' (variable reference), 'quoted' (string literal) or 'bare' (unquoted literal)."""
    s = str(expr).strip()
    if s.startswith("@"):
        return "var"
    if is_quoted(s):
        return "quoted"
    # A legacy name may itself hold a dot; an exact match wins over a path.
    if s in runtime_vars:
        return "var"
    base, _ = split_var_path(s)
    return "var" if base in runtime_vars else "bare"

def auto_cast(value):
    """'true' -> True, '10' -> 10, '2.5' -> 2.5; everything else is returned unchanged."""
    if not isinstance(value, str):
        return value
    s = value.strip()
    if s.lower() == "true":
        return True
    if s.lower() == "false":
        return False
    if _INT_RE.match(s):
        return int(s)
    if _FLOAT_RE.match(s):
        return float(s)
    return value

def resolve_reference_key(key, runtime_vars, parent_window):
    """Resolve one path key, keeping literal keys literal."""
    if not isinstance(key, VariableRef):
        return key
    return resolve_val(key.expression, runtime_vars, parent_window, strict=True)

def resolve_reference_keys(keys, runtime_vars, parent_window):
    return [resolve_reference_key(key, runtime_vars, parent_window)
            for key in keys]

def coerce_container_key(container, key):
    """Use a numeric string from a variable as a list, text or folder index."""
    if isinstance(key, str) and isinstance(container, (list, str)):
        text = key.strip()
        if _INT_RE.match(text):
            return int(text)
    return key

def walk_resolved_path(obj, keys):
    for key in keys:
        obj = walk_path(obj, [coerce_container_key(obj, key)])
    return obj

def resolve_val(val_str, runtime_vars, parent_window=None, strict=False):
    if not isinstance(val_str, str):
        return val_str

    clean_val = val_str.strip()
    var_expr = clean_val.lstrip("@")

    # A legacy name may itself hold a dot; an exact match wins over a path.
    if var_expr in runtime_vars:
        resolved = runtime_vars[var_expr]
        if parent_window:
            log_verbose(parent_window, f"[VERBOSE RESOLVE] Lookup variable '@{var_expr}' -> {repr(resolved)} [Type: {type(resolved).__name__}]")
        return resolved

    # quoted literal strings
    if is_quoted(clean_val):
        lit_val = clean_val[1:-1]
        if parent_window:
            log_verbose(parent_window, f"[VERBOSE RESOLVE] Literal string '{val_str}' -> {repr(lit_val)}")
        return lit_val

    # Paths through dictionaries, lists, and folders: cfg.key, items[0],
    # items[0].name, @data['a'][0], @folder[1][1].  A subscript that starts
    # with @ is another reference, so @items[@i] uses @i as the index.
    if not is_quoted(clean_val):
        parts = reference_parts(var_expr)
        base = str(parts[0]) if parts else ""
        keys = list(parts[1:]) if parts else []
        if base and base in runtime_vars:
            try:
                resolved_keys = resolve_reference_keys(
                    keys, runtime_vars, parent_window)
                resolved = walk_resolved_path(
                    runtime_vars[base], resolved_keys)
            except (KeyError, IndexError, TypeError, OSError) as e:
                raise ValueError(f"Cannot resolve '{val_str}': {e!r}") from e
            if parent_window:
                log_verbose(parent_window, f"[VERBOSE RESOLVE] Lookup path '{val_str}' -> {repr(resolved)} [Type: {type(resolved).__name__}]")
            return resolved
        if strict and clean_val.startswith("@"):
            raise ValueError(f"Variable '{clean_val}' does not exist.")

    if parent_window:
        log_verbose(parent_window, f"[VERBOSE RESOLVE] Unresolved literal/value '{val_str}'")
    return val_str

def resolve_path(value, runtime_vars, parent_window=None):
    """A file or folder setting, resolving only an explicit ``@variable``.

    Paths are literals.  A bare name may happen to match a variable (a
    folder called ``data``, say), and brackets in a filename are not list
    subscripts, so passing a path through :func:`resolve_val` would silently
    turn it into something else.  An explicit ``@folder[1]`` is still a
    variable reference and is resolved normally.
    """
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text.startswith("@"):
        return text
    return resolve_val(text, runtime_vars, parent_window)

def resolve_typed(expr, runtime_vars, parent_window=None):
    """Like resolve_val, but unquoted literals get their natural type (5 -> int, true -> bool)."""
    kind = classify_expr(expr, runtime_vars) if isinstance(expr, str) else "var"
    value = resolve_val(expr, runtime_vars, parent_window)
    return auto_cast(value) if kind == "bare" else value

def detach(value):
    """Containers are copied so two variables never alias the same list/dict."""
    return copy.deepcopy(value) if isinstance(value, (dict, list)) else value

def get_container(action, key, runtime_vars, parent_window, expected, label):
    raw = action.get(key, "")
    obj = resolve_val(raw, runtime_vars, parent_window)
    if not isinstance(obj, expected):
        raise TypeError(f"'{raw}' is not a {label} (got {type(obj).__name__}).")
    return obj

def set_variable_target(target, value, runtime_vars, parent_window,
                         action_name="Set Variable"):
    """Write ``value`` to a variable or to an item addressed by a path."""
    target = str(target or "").strip().lstrip("@")
    if not target:
        raise ValueError(
            f"{action_name} needs a variable or item before '='.")

    # A legacy variable name may itself contain a dot, so an exact top-level
    # name wins over reading it as a path.
    if target in runtime_vars:
        base, keys = target, []
    else:
        parts = reference_parts(target)
        base = str(parts[0]) if parts else ""
        keys = list(parts[1:]) if parts else []
    if not base:
        raise ValueError(
            f"{action_name} could not read the target '{target}'.")

    if not keys:
        runtime_vars[base] = value
        return

    if base not in runtime_vars:
        raise KeyError(f"Variable '@{base}' does not exist")

    # A subflow may read a parent container, but changing its contents would
    # leak through the scope boundary.  Assigning a local copy first keeps the
    # write local and makes the intent explicit.
    local = getattr(runtime_vars, "local", None)
    if isinstance(local, dict) and base not in local:
        raise ValueError(
            f"Cannot change the parent container '@{base}' from a subflow. "
            f"Copy it into a local variable first.")
    resolved_keys = resolve_reference_keys(keys, runtime_vars, parent_window)
    container = runtime_vars[base]
    for path_key in resolved_keys[:-1]:
        container = walk_path(
            container, [coerce_container_key(container, path_key)])
    key = coerce_container_key(container, resolved_keys[-1])

    if isinstance(container, list):
        if not isinstance(key, int):
            raise TypeError(
                f"List index must be a whole number, not {key!r}.")
        if not -len(container) <= key < len(container):
            raise IndexError(
                f"Index {key} out of range "
                f"(list has {len(container)} items)")
        container[key] = value
    elif isinstance(container, dict):
        container[key] = value
    else:
        if (isinstance(container, str)
                and isinstance(key, int)
                and os.path.isdir(container)):
            raise TypeError(
                "Folders are read-only; copy an entry with "
                "a read like 'copy = @folder[0]' instead.")
        raise TypeError(
            f"Cannot assign into a "
            f"{type(container).__name__} at '@{target}'.")
