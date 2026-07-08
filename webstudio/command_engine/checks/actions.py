# -*- coding: utf-8 -*-
"""Readiness checks for the action commands."""

from webstudio.actions.registry import get_spec, validate_action
from webstudio.actions.tree import (
    ActionTreeError, action_list, action_path, action_placement_target, holds,
    is_block_action, split_action_placement,
)
from webstudio.command_engine.builders import (
    action_with_settings, setting_keys,
)
from webstudio.command_engine.checks.common import (
    project_is_locked, settings_of,
)
from webstudio.command_engine.language import (
    CommandError, canonical_action_name,
)


def check_action_settings(name, settings):
    """Refuse a setting the action does not have, or one it owns itself."""
    spec = get_spec(name)
    if spec is None:
        raise CommandError(f"There is no action called \"{name}\".")
    allowed = set()
    for param in spec.params_with_retry:
        allowed.add(param.key)
        allowed.update(param.aliases)
    items = settings.items() if hasattr(settings, "items") else settings
    for key, _value in items:
        if key in ("id", "name", "children", "collapsed"):
            raise CommandError(f"\"{key}\" cannot be set by hand.")
        if key not in allowed:
            raise CommandError(
                f"\"{key}\" is not a setting of \"{name}\".")


def _check_action_add(provided, project, command):
    """Whether the action described by the line is one that can run."""
    if project is not None and project_is_locked(project):
        return False
    name = canonical_action_name(provided.get("action"))
    if get_spec(name) is None:
        return False

    settings = settings_of(command, provided)
    settings, placement = split_action_placement(settings)
    if placement:
        if project is None:
            return False
        try:
            action_placement_target(project.actions, placement)
        except ActionTreeError:
            return False

    action = action_with_settings(
        project, {"name": name}, settings)
    return not validate_action(
        action, variables=getattr(project, "variables", None),
        subflows=getattr(project, "subflows", None))


def _check_action_edit(provided, project, command):
    """Whether the action, changed as the line says, could run."""
    if project is None or project_is_locked(project):
        return False
    try:
        _path, action = action_path(project.actions,
                                    provided.get("action"))
    except ActionTreeError:
        return False
    settings = settings_of(command, provided)
    merged = action_with_settings(project, action, settings)
    keys = setting_keys(str(action.get("name") or ""), settings)
    return not validate_action(
        merged, only=keys, variables=getattr(project, "variables", None),
        subflows=getattr(project, "subflows", None))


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


def _check_action_move_count(provided, project, command):
    """Whether an up/down move stays inside the action's list."""
    if project is None or project_is_locked(project):
        return False
    try:
        path, _action = action_path(project.actions,
                                    provided.get("action"))
    except ActionTreeError:
        return False
    try:
        count = int(str(provided.get("count") or "1").strip())
    except (TypeError, ValueError):
        return False
    if count < 1:
        return False
    direction = 1 if str(command.get("id", "")).endswith("down") else -1
    holding = action_list(project.actions, path)
    target = (path[-1] - 1) + direction * count
    return 0 <= target < len(holding)


CHECKS = {
    "action.add": _check_action_add,
    "action.edit": _check_action_edit,
    "action.delete": _check_action_delete,
    "action.move": _check_action_move,
    "action.move_count": _check_action_move_count,
    "action.parent": _check_action_parent,
    "action.unparent": _check_action_unparent,
}
