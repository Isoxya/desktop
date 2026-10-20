# -*- coding: utf-8 -*-
"""Looking after a project's own subflows: create, rename, move and delete.

Like :mod:`webstudio.graph.edit` these take the editor's command target and
record one undo step.  A subflow is called by name, so renaming one rewrites
every ``Call_Subflow`` that names it, in the project and in its other
subflows.
"""

from webstudio.actions.tree import iter_actions
from webstudio.graph.edit import GraphEditError, _guard
from webstudio.project.local_subflows import (
    clean_name, find_local, local_record, name_problem,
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


def _called_names(target):
    """The names every ``Call_Subflow`` in the document points at."""
    names = set()
    for items in _lists(target):
        for action in iter_actions(items):
            if action.get("name") != "Call_Subflow":
                continue
            name = clean_name(action.get("subflow")).lower()
            if name:
                names.add(name)
    return names


def calls_of(target, name):
    """Every ``Call_Subflow`` in the document that names ``name``."""
    wanted = clean_name(name).lower()
    return [action for items in _lists(target) for action in iter_actions(items)
            if action.get("name") == "Call_Subflow"
            and clean_name(action.get("subflow")).lower() == wanted]


def unused(target):
    """The local subflows nothing calls."""
    used = _called_names(target)
    return [record for record in target.local_subflows
            if clean_name(record["name"]).lower() not in used]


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


def move_local(target, name, beside, place="above"):
    """Move a subflow just above or under another one in the list.

    The order is only how the project presents its subflows; calls are by
    name, so moving one changes no actions.
    """
    _guard(target)
    record = _find(target, name)
    neighbour = _find(target, beside)
    if record is neighbour:
        return False
    place = "under" if str(place).lower() == "under" else "above"
    target.push_undo_state()
    target.local_subflows.remove(record)
    index = target.local_subflows.index(neighbour)
    if place == "under":
        index += 1
    target.local_subflows.insert(index, record)
    target.command_changed()
    return True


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
