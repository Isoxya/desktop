# -*- coding: utf-8 -*-
"""Looking after a project's own subflows: rename, delete, move to and from
the library.

Like :mod:`webstudio.graph.edit` these take the editor's command target and
record one undo step.  A subflow is called by name, so renaming one rewrites
every ``Call_Subflow`` that names it, in the project and in its other
subflows.
"""

import copy

from webstudio.actions.tree import iter_actions
from webstudio.graph.edit import GraphEditError, _guard
from webstudio.project.local_subflows import (
    clean_name, find_local, is_local, local_record, name_problem,
    unique_name,
)
from webstudio.project.subflows import (
    create_subflow, ensure_subflow_loaded, find_subflow,
)


def _lists(target):
    """Every action list of the document: the project's and each subflow's."""
    found = list(getattr(target, "document_actions", None) or [])
    if not found:
        found = [target.actions]
    found += [record.get("actions") or [] for record in target.local_subflows]
    unique, seen = [], set()
    for items in found:
        if id(items) not in seen:
            seen.add(id(items))
            unique.append(items)
    return unique


def calls_of(target, name):
    """Every ``Call_Subflow`` in the document that names ``name``."""
    wanted = clean_name(name).lower()
    return [action for items in _lists(target) for action in iter_actions(items)
            if action.get("name") == "Call_Subflow"
            and clean_name(action.get("subflow")).lower() == wanted]


def unused(target):
    """The local subflows nothing calls."""
    return [record for record in target.local_subflows
            if not calls_of(target, record["name"])]


def _library_names(target):
    return {str(item.get("name") or "").lower()
            for item in getattr(target, "subflows", None) or []
            if not is_local(item)}


def _find(target, name):
    record = find_local(target.local_subflows, name)
    if record is None:
        raise GraphEditError(f'This project has no subflow "{name}".')
    return record


def _open(target, name):
    active = str(getattr(target, "active_local_subflow", "") or "")
    return active and active.lower() == clean_name(name).lower()


def create_local(target, name):
    """Add an empty subflow to the project and return its record."""
    _guard(target)
    problem = name_problem(name)
    if problem:
        raise GraphEditError(problem)
    name = clean_name(name)
    if find_local(target.local_subflows, name) is not None:
        raise GraphEditError(f'This project already has a subflow "{name}".')
    if name.lower() in _library_names(target):
        raise GraphEditError(
            f'A library subflow is called "{name}"; choose another name.')
    record = local_record(name)
    target.push_undo_state()
    target.local_subflows.append(record)
    target.command_changed()
    return record


def rename_local(target, old, new):
    """Give a subflow another name, and point its callers at it."""
    _guard(target)
    record = _find(target, old)
    problem = name_problem(new)
    if problem:
        raise GraphEditError(problem)
    new = clean_name(new)
    if new == record["name"]:
        return 0
    other = find_local(target.local_subflows, new)
    if other is not None and other is not record:
        raise GraphEditError(f'This project already has a subflow "{new}".')
    if new.lower() in _library_names(target):
        raise GraphEditError(
            f'A library subflow is called "{new}"; choose another name.')
    callers = calls_of(target, record["name"])
    target.push_undo_state()
    for action in callers:
        action["subflow"] = new
    record["name"] = record["id"] = new
    if _open(target, old):
        target.active_subflow_id = new
        if hasattr(target, "rename_active_local"):
            target.rename_active_local(new)
    target.command_changed()
    return len(callers)


def delete_local(target, name):
    """Remove a subflow nothing calls."""
    _guard(target)
    record = _find(target, name)
    callers = calls_of(target, record["name"])
    if callers:
        raise GraphEditError(
            f'"{record["name"]}" is still called by {len(callers)} '
            f'action{"s" if len(callers) != 1 else ""}.')
    if _open(target, name):
        raise GraphEditError("Go back to the project before deleting it.")
    target.push_undo_state()
    target.local_subflows.remove(record)
    target.command_changed()


def delete_unused(target):
    """Remove every subflow nothing calls; returns how many went."""
    _guard(target)
    gone = [record for record in unused(target)
            if not _open(target, record["name"])]
    if not gone:
        return 0
    target.push_undo_state()
    for record in gone:
        target.local_subflows.remove(record)
    target.command_changed()
    return len(gone)


def promote_local(target, name, directory=None):
    """Move a subflow into the application library, for every project.

    The calls keep working: they name the subflow, and the library now holds
    one with that name.  The library file is not undone by Undo.
    """
    _guard(target)
    record = _find(target, name)
    if name and _open(target, name):
        raise GraphEditError("Go back to the project first.")
    if record["name"].lower() in _library_names(target):
        raise GraphEditError(
            f'The library already has a subflow "{record["name"]}". Rename '
            "this one first.")
    other_locals = {item["name"].lower() for item in target.local_subflows
                    if item is not record}
    needs = sorted({
        clean_name(action.get("subflow")) for action in iter_actions(
            record.get("actions") or [])
        if action.get("name") == "Call_Subflow"
        and clean_name(action.get("subflow")).lower() in other_locals})
    if needs:
        raise GraphEditError(
            "It calls subflows that only this project has ("
            + ", ".join(needs) + "). Move those first.")
    try:
        path = create_subflow(
            record["name"], copy.deepcopy(record.get("actions") or []),
            copy.deepcopy(record.get("variables") or {}), {},
            subflow_inputs=record.get("subflow_inputs"),
            subflow_description=record.get("subflow_description") or None,
            subflow_input_descriptions=(
                record.get("subflow_input_descriptions") or None),
            directory=directory)
    except (OSError, ValueError) as exc:
        raise GraphEditError(f"Could not add it to the library: {exc}") from exc
    target.push_undo_state()
    target.local_subflows.remove(record)
    target.command_changed()
    return path


def copy_to_project(target, reference):
    """Make a project copy of a library subflow.

    The copy hides the library one for this project, so editing it changes
    nothing anywhere else.  Returns the new record.
    """
    _guard(target)
    library = find_subflow(
        [item for item in target.subflows if not is_local(item)], reference)
    if library is None:
        raise GraphEditError(f'There is no library subflow "{reference}".')
    library = ensure_subflow_loaded(library)
    name = str(library.get("name") or "")
    if find_local(target.local_subflows, name) is not None:
        raise GraphEditError(f'This project already has a subflow "{name}".')
    record = local_record(
        unique_name(target.local_subflows, name),
        copy.deepcopy(library.get("actions") or []),
        copy.deepcopy(library.get("variables") or {}),
        copy.deepcopy(library.get("subflow_inputs")),
        library.get("subflow_description") or "",
        library.get("subflow_input_descriptions") or {})
    target.push_undo_state()
    target.local_subflows.append(record)
    target.command_changed()
    return record
