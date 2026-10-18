# -*- coding: utf-8 -*-
"""Changing the workflow from the graph.

Every function here takes a *command target* (the editor's window as the
command engine sees it) and changes the action tree the same way the list
does: one undo step, then the editor redraws and saves.  Nothing here knows
about GTK.

The graph never holds a different workflow from the list.  A flow wire is
the order of the list, so *connecting* one card to another is *moving* it to
run right after that card, and the cards around its old place join up.
"""

from webstudio.actions.registry import get_spec, normalize_action
from webstudio.actions.tree import (
    ActionTreeError, action_list, action_path, holds,
)
from webstudio.graph.level import IMPLICIT_ELSE, NEXT, START
from webstudio.graph.refs import Access
from webstudio.graph.rewire import (
    RewireError, fill_param, output_name, reference_text, rewrite_output,
    rewrite_param,
)


class GraphEditError(ValueError):
    """The change was refused; the message says why."""


_FOLLOWERS = {"if": ("else_if", "else"), "try": ("catch", "finally")}


def _role(action):
    spec = get_spec(str(action.get("name") or ""))
    return spec.block_role if spec is not None else ""


def _index_of(items, action):
    for index, item in enumerate(items):
        if item is action:
            return index
    raise GraphEditError("That action is not there any more.")


def unit_length(items, index):
    """How many actions move together with the one at ``index``: an If with
    its Else If and Else, or a Try with its Catch and Finally."""
    followers = _FOLLOWERS.get(_role(items[index]), ())
    count = 1
    while (followers and index + count < len(items)
           and _role(items[index + count]) in followers):
        count += 1
    return count


def _guard(target):
    if target.edits_locked():
        raise GraphEditError("This project is locked, so nothing was changed.")
    if getattr(target, "is_running", False):
        raise GraphEditError("Stop the workflow before changing it.")


def _find(target, action_id):
    try:
        return action_path(target.actions, action_id)
    except ActionTreeError as exc:
        raise GraphEditError(str(exc)) from exc


def container_list(target, container_id=""):
    """The list of actions a canvas shows."""
    if not container_id:
        return target.actions
    _path, action = _find(target, container_id)
    children = action.get("children")
    if not isinstance(children, list):
        raise GraphEditError("That action cannot hold other actions.")
    return children


def _movable(items, index):
    role = _role(items[index])
    if role in ("catch", "finally"):
        raise GraphEditError(
            "Catch and Finally stay with their Try. Move the Try instead.")
    if role in ("else_if", "else"):
        raise GraphEditError(
            "Else paths stay with their If. Move the If instead.")


def _changed(target):
    target.command_changed()


# -- order ------------------------------------------------------------------ #
def _followers(action):
    role = _role(action)
    if role in ("if", "else_if", "else"):
        return ("else_if", "else")
    if role in ("try", "catch", "finally"):
        return ("catch", "finally")
    return ()


def _after(destination, anchor):
    """Where something goes to run right after ``anchor``: past the Else
    paths or the Catch and Finally that belong to it."""
    index = _index_of(destination, anchor)
    followers = _followers(anchor)
    while (index + 1 < len(destination)
           and _role(destination[index + 1]) in followers):
        index += 1
    return index + 1


def _check_anchor(destination, anchor):
    index = _index_of(destination, anchor)
    following = (destination[index + 1]
                 if index + 1 < len(destination) else None)
    if (_role(anchor) in ("try", "catch") and following is not None
            and _role(following) in ("catch", "finally")):
        raise GraphEditError(
            "Connect from the last of Try, Catch and Finally, or the "
            "action would end up between them.")


def _take(target, action_id, where):
    """Cut a card (with the actions bound to it) out of its list and put it
    somewhere else.

    ``where(unit)`` says ``(destination, anchor, owner)``: the list (or a
    function that makes it), the action to follow or ``None`` for the front,
    and the action whose inside the list is, so a card is never moved into
    itself.  Nothing changes until every check has passed.
    """
    _guard(target)
    path, action = _find(target, action_id)
    holding = action_list(target.actions, path)
    index = _index_of(holding, action)
    _movable(holding, index)
    count = unit_length(holding, index)
    unit = holding[index:index + count]
    destination, anchor, owner = where(unit)
    if anchor is not None and any(anchor is member for member in unit):
        return False
    for member in unit:
        if owner is not None and (owner is member or holds(member, owner)):
            raise GraphEditError("An action cannot be moved inside itself.")
    if not callable(destination) and destination is holding:
        if anchor is None and index == 0:
            return False
        if anchor is not None and _after(destination, anchor) == index:
            return False
    target.push_undo_state()
    if callable(destination):
        destination = destination()
        # Making the list may have added an action beside this one.
        index = _index_of(holding, action)
    del holding[index:index + count]
    position = 0 if anchor is None else _after(destination, anchor)
    destination[position:position] = unit
    _changed(target)
    return True


def move_after(target, action_id, after_id):
    """Make ``action_id`` run right after ``after_id``."""
    def where(_unit):
        path, anchor = _find(target, after_id)
        holding = action_list(target.actions, path)
        _check_anchor(holding, anchor)
        return holding, anchor, anchor

    return _take(target, action_id, where)


def move_to_start(target, action_id, container_id=""):
    """Make ``action_id`` the first action of a list."""
    def where(_unit):
        owner = _find(target, container_id)[1] if container_id else None
        return container_list(target, container_id), None, owner

    return _take(target, action_id, where)


def branch_list(target, head_id, pin):
    """The list an out path of an If holds, made on demand when it is the
    path of an If that has no Else yet (the caller records the undo step).
    """
    path, head = _find(target, head_id)
    if pin != IMPLICIT_ELSE:
        member = _find(target, pin)[1]
        children = member.get("children")
        if not isinstance(children, list):
            member["children"] = children = []
        return children
    holding = action_list(target.actions, path)
    index = _index_of(holding, head)
    end = index + unit_length(holding, index)
    if _role(holding[end - 1]) == "else":
        return holding[end - 1]["children"]
    made = normalize_action({"name": "Else_Block"})
    holding.insert(end, made)
    return made["children"]


def move_into_branch(target, action_id, head_id, pin):
    """Make ``action_id`` the first action on an out path of an If."""
    def where(_unit):
        head = _find(target, head_id)[1]
        owner = head if pin == IMPLICIT_ELSE else _find(target, pin)[1]
        return (lambda: branch_list(target, head_id, pin)), None, owner

    return _take(target, action_id, where)


def ensure_else(target, head_id):
    """The list of an If's Else, making the Else first if it has none.

    The change is recorded for undo.
    """
    _guard(target)
    path, head = _find(target, head_id)
    holding = action_list(target.actions, path)
    index = _index_of(holding, head)
    if _role(head) != "if":
        raise GraphEditError("Only an If has Else paths.")
    end = index + unit_length(holding, index)
    if _role(holding[end - 1]) == "else":
        return holding[end - 1]["children"]
    target.push_undo_state()
    made = normalize_action({"name": "Else_Block"})
    holding.insert(end, made)
    _changed(target)
    return made["children"]


def add_branch(target, head_id, role="else_if"):
    """Give an If an Else If or an Else."""
    _guard(target)
    path, head = _find(target, head_id)
    holding = action_list(target.actions, path)
    index = _index_of(holding, head)
    count = unit_length(holding, index)
    members = holding[index:index + count]
    if _role(head) != "if":
        raise GraphEditError("Only an If has Else paths.")
    if role == "else":
        if any(_role(member) == "else" for member in members):
            raise GraphEditError("This If already has an Else.")
        name, position = "Else_Block", index + count
    else:
        name = "Else_If"
        position = index + count - (
            1 if _role(members[-1]) == "else" else 0)
    target.push_undo_state()
    made = normalize_action({"name": name})
    holding.insert(position, made)
    _changed(target)
    return made


def insertion_after(target, action_id):
    """``(list, index)`` for a new action that runs right after a card."""
    path, anchor = _find(target, action_id)
    holding = action_list(target.actions, path)
    _check_anchor(holding, anchor)
    return holding, _after(holding, anchor)


def insertion_in_branch(target, head_id, pin):
    """``(list, index)`` for a new action at the start of an out path of an
    If.  An If with no Else gets one first."""
    if pin == IMPLICIT_ELSE:
        return ensure_else(target, head_id), 0
    return branch_list(target, head_id, pin), 0


# -- cards ------------------------------------------------------------------- #
def delete_card(target, action_id):
    """Remove a card; an If goes with its Else paths."""
    _guard(target)
    path, action = _find(target, action_id)
    holding = action_list(target.actions, path)
    index = _index_of(holding, action)
    count = unit_length(holding, index) if _role(action) == "if" else 1
    target.push_undo_state()
    del holding[index:index + count]
    _changed(target)
    return count


def set_position(target, action_id, x, y, undo=True):
    """Remember where a card was put."""
    _guard(target)
    _path, action = _find(target, action_id)
    value = [int(round(x)), int(round(y))]
    if action.get("graph_pos") == value:
        return False
    if undo:
        target.push_undo_state()
    action["graph_pos"] = value
    _changed(target)
    return True


def clear_positions(target, action_ids):
    """Let the cards be placed automatically again."""
    _guard(target)
    actions = []
    for action_id in action_ids:
        _path, action = _find(target, action_id)
        if "graph_pos" in action:
            actions.append(action)
    if not actions:
        return 0
    target.push_undo_state()
    for action in actions:
        del action["graph_pos"]
    _changed(target)
    return len(actions)


# -- variables ----------------------------------------------------------------- #
def set_input(target, owner_id, port, source_root, source_path=()):
    """Make the action ``owner_id`` read ``source`` where it read ``port``."""
    _guard(target)
    if not owner_id:
        raise GraphEditError(
            "That input belongs to an action inside the block. Open the "
            "block to change it.")
    try:
        new = reference_text(source_root, source_path)
    except RewireError as exc:
        raise GraphEditError(str(exc)) from exc
    _path, action = _find(target, owner_id)
    spec = get_spec(str(action.get("name") or ""))
    old = Access(port.root, tuple(port.path))
    edited = dict(action)
    changed = False
    for key in port.params:
        param = spec.param(key) if spec is not None else None
        changed |= rewrite_param(edited, param or key, old, new)
    if not changed:
        raise GraphEditError("The action did not change.")
    target.push_undo_state()
    action.clear()
    action.update(edited)
    _changed(target)
    return new


def set_output(target, owner_id, port, variable_root, variable_path=()):
    """Make the action ``owner_id`` save into a different variable, where it
    saved into ``port``."""
    _guard(target)
    if not owner_id:
        raise GraphEditError(
            "That output belongs to an action inside the block. Open the "
            "block to change it.")
    try:
        name = output_name(variable_root, variable_path)
    except RewireError as exc:
        raise GraphEditError(str(exc)) from exc
    _path, action = _find(target, owner_id)
    spec = get_spec(str(action.get("name") or ""))
    edited = dict(action)
    changed = False
    for key in port.params:
        param = spec.param(key) if spec is not None else None
        changed |= rewrite_output(
            edited, param or key, variable_root, variable_path)
    if not changed:
        raise GraphEditError("The action did not change.")
    target.push_undo_state()
    action.clear()
    action.update(edited)
    _changed(target)
    return name


def fill_output(target, action_id, param_key, variable_root,
                variable_path=()):
    """Make a result setting that names no variable yet save into one."""
    _guard(target)
    try:
        name = output_name(variable_root, variable_path)
    except RewireError as exc:
        raise GraphEditError(str(exc)) from exc
    _path, action = _find(target, action_id)
    spec = get_spec(str(action.get("name") or ""))
    param = spec.param(param_key) if spec is not None else None
    if param is None:
        raise GraphEditError("That setting does not exist.")
    edited = dict(action)
    if not rewrite_output(edited, param, variable_root, variable_path):
        raise GraphEditError("The action did not change.")
    target.push_undo_state()
    action.clear()
    action.update(edited)
    _changed(target)
    return name


def fill_input(target, action_id, param_key, source_root, source_path=()):
    """Write a variable into a setting that did not use one."""
    _guard(target)
    try:
        new = reference_text(source_root, source_path)
    except RewireError as exc:
        raise GraphEditError(str(exc)) from exc
    _path, action = _find(target, action_id)
    spec = get_spec(str(action.get("name") or ""))
    param = spec.param(param_key) if spec is not None else None
    if param is None:
        raise GraphEditError("That setting does not exist.")
    target.push_undo_state()
    fill_param(action, param, new)
    _changed(target)
    return new


def connect_flow(target, source_id, pin, destination_id, container_id=""):
    """Run ``destination_id`` right after the path ``pin`` of ``source_id``.

    ``source_id`` is a card, or :data:`START` for the beginning of the list
    that ``container_id`` holds.
    """
    if source_id == START:
        return move_to_start(target, destination_id, container_id)
    if pin in (NEXT, "", None):
        return move_after(target, destination_id, source_id)
    return move_into_branch(target, destination_id, source_id, pin)
