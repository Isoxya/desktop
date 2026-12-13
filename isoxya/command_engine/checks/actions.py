# -*- coding: utf-8 -*-
"""Readiness checks for the action commands."""

from isoxya.actions.registry import get_spec, normalize_action_settings
from isoxya.actions.tree import (
    STRUCTURAL_KEYS, ActionTreeError, action_path, action_placement_target,
    holds, is_block_action, split_action_placement,
)
from isoxya.command_engine.checks.common import (
    project_is_locked, settings_of,
)
from isoxya.command_engine.language import (
    CommandError, canonical_action_name,
)


def check_action_settings(name, settings):
    """Refuse a setting the action does not have, or one it owns itself."""
    spec = get_spec(name)
    if spec is None:
        raise CommandError(f"There is no action called \"{name}\".")
    allowed = {param.key for param in spec.params_with_retry}
    items = normalize_action_settings(spec, settings)
    for key, _value in items.items():
        if key in STRUCTURAL_KEYS:
            raise CommandError(f"\"{key}\" cannot be set by hand.")
        if key not in allowed:
            keys = ", ".join(sorted(allowed))
            raise CommandError(
                f"\"{key}\" is not a setting of \"{name}\". "
                f"Allowed settings: {keys}.")


def _check_action_add(provided, project, command):
    """Whether the action can be added.

    Value validation happens at editor run time.  Here only the action name,
    lock state and placement matter, so an unfinished card can be created and
    wired up in the graph.
    """
    if project is not None and project_is_locked(project):
        return False
    name = canonical_action_name(provided.get("action"))
    if get_spec(name) is None:
        return False

    settings = settings_of(command, provided)
    _settings, placement = split_action_placement(settings)
    if placement:
        if project is None:
            return False
        try:
            action_placement_target(project.actions, placement)
        except ActionTreeError:
            return False
    return True


def _check_action_execute(provided, project, command):
    """Whether a transient action can be built and run.

    Executing never edits the project, so a locked project is still allowed.
    Placement keys are not meaningful for a detached action.
    """
    name = canonical_action_name(provided.get("action"))
    spec = get_spec(name)
    if spec is None or spec.is_block:
        return False
    settings = settings_of(command, provided)
    _settings, placement = split_action_placement(settings)
    return not placement


def _check_run_action(provided, project, command):
    """Whether the named action or block can be run as a scope."""
    if project is None:
        return False
    try:
        _path, action = action_path(project.actions, provided.get("action"))
    except ActionTreeError:
        return False
    name = str(action.get("name") or "")
    return name not in (
        "Catch_Block", "Finally_Block", "Else_If", "Else_Block")


def _check_run_document(provided, project, command):
    """Whether the open document has anything to run."""
    return project is not None and bool(getattr(project, "actions", None))


def _check_run_stop(provided, project, command):
    """Stopping is always available; the handler says when nothing runs."""
    return True


def _check_action_edit(provided, project, command):
    """Whether the action exists and can be edited; values are checked at run."""
    if project is None or project_is_locked(project):
        return False
    try:
        action_path(project.actions, provided.get("action"))
    except ActionTreeError:
        return False
    return True


def _check_action_parent(provided, project, command):
    """Whether the action can go inside the block that was named."""
    if project is None or project_is_locked(project):
        return False
    try:
        _child_path, child = action_path(project.actions,
                                         provided.get("action"))
        _parent_path, parent = action_path(project.actions,
                                           provided.get("parent"))
    except ActionTreeError:
        return False
    if parent is child or holds(child, parent):
        return False
    return is_block_action(parent)


def _check_action_move(provided, project, command):
    """Whether the action can go above or under the one that was named."""
    if project is None or project_is_locked(project):
        return False
    try:
        _path, action = action_path(project.actions,
                                    provided.get("action"))
    except ActionTreeError:
        return False
    try:
        _target_path, target = action_path(project.actions,
                                           provided.get("target"))
    except ActionTreeError:
        return False
    return action is not target and not holds(action, target)


def _check_action_unparent(provided, project, command):
    """Whether the action sits inside another one."""
    if project is None or project_is_locked(project):
        return False
    try:
        path, _action = action_path(project.actions, provided.get("action"))
    except ActionTreeError:
        return False
    return len(path) >= 2


def _check_action_delete(provided, project, command):
    """Whether the action to delete is still in the workflow."""
    if project is None or project_is_locked(project):
        return False
    try:
        action_path(project.actions, provided.get("action"))
    except ActionTreeError:
        return False
    return True


CHECKS = {
    "action.add": _check_action_add,
    "action.execute": _check_action_execute,
    "run.action": _check_run_action,
    "run.document": _check_run_document,
    "run.stop": _check_run_stop,
    "action.edit": _check_action_edit,
    "action.delete": _check_action_delete,
    "action.move": _check_action_move,
    "action.parent": _check_action_parent,
    "action.unparent": _check_action_unparent,
}
