# -*- coding: utf-8 -*-
"""Walking variables, finding a path, and choosing where a new value goes."""

import os

from webstudio.variables.errors import VariableError
from webstudio.variables.names import name_problem, normalize_name
from webstudio.variables.references import (
    creation_target, format_path, path_parts,
)
from webstudio.utils.paths import folder_entry, looks_like_folder_path


class VariablePathError(VariableError):
    """A variable path that does not name an existing place."""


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
    :class:`VariablePathError` when there is no such variable.
    """
    reference = str(reference or "").strip().lstrip("@")
    if not reference:
        raise VariablePathError("No variable was named.")

    # A legacy name may itself hold a dot; keep it addressable whole.
    if isinstance(variables, dict) and reference in variables:
        return variables, reference, variables[reference]

    segments = path_parts(reference)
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
            raise VariablePathError(
                f"There are several variables called \"{key}\".")
    raise VariablePathError(f"There is no variable called \"{reference}\".")


def variable_add_target(variables, reference):
    """Where a path-addressed add puts its new value.

    Returns ``(container, key, is_list, container_parts)``.  The container
    must already exist and be a dictionary or a list; a list key is the
    insertion position.  Raises :class:`VariablePathError` when the path
    cannot name a new item.
    """
    try:
        parts, key, append = creation_target(reference)
    except VariableError as exc:
        raise VariablePathError(str(exc)) from exc
    if parts:
        _parent, _key, container = find_variable(
            variables, format_path(parts))
    else:
        container = variables

    if isinstance(container, dict):
        if append:
            raise VariablePathError(
                "A dictionary needs a key, not a list append.")
        if key is None or isinstance(key, bool):
            raise VariablePathError("A dictionary item needs a key.")
        if isinstance(key, int):
            key = str(key)
        if not isinstance(key, str) or not key.strip():
            raise VariablePathError("A dictionary item needs a key.")
        if not parts:
            key = normalize_name(key)
            problem = name_problem(key)
            if problem:
                raise VariablePathError(problem)
        if key in container:
            raise VariablePathError(
                f"\"{format_path(parts + [key])}\" already exists.")
        return container, key, False, parts

    if isinstance(container, list):
        if append:
            index = len(container)
        else:
            if isinstance(key, bool) or not isinstance(key, int):
                raise VariablePathError(
                    "A list item is addressed by its position.")
            index = key
            if index < 0 or index > len(container):
                raise VariablePathError(
                    f"The list has no place {index} to add an item.")
        return container, index, True, parts

    where = format_path(parts) or "the project"
    raise VariablePathError(f"\"{where}\" cannot hold other variables.")


def walk_path(obj, keys):
    """Follow dict keys, list indexes, and folder indexes without eval().

    A folder variable is a path string.  An integer subscript on a directory
    names a child path in natural order, and a child that is itself a
    directory can be indexed again (``folder[1][1]``).  Ordinary strings keep
    their existing character-indexing behavior.
    """
    for key in keys:
        if isinstance(key, int) and isinstance(obj, str):
            if os.path.isdir(obj):
                obj = folder_entry(obj, key)
                continue
            if os.path.exists(obj):
                raise NotADirectoryError(f"'{obj}' is not a folder")
            if looks_like_folder_path(obj):
                raise FileNotFoundError(f"Folder '{obj}' does not exist")
        obj = obj[key]
    return obj
