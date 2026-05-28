# -*- coding: utf-8 -*-
"""Readiness checks for undo, redo, copy and paste."""

from webstudio.actions.tree import (
    ActionTreeError, action_path, action_placement_target,
)
from webstudio.command_engine.checks.common import (
    project_is_locked, settings_of,
)


def _check_edit_undo(provided, project, command):
    """Whether there is a change to undo."""
    return bool(project is not None
                and not project_is_locked(project)
                and getattr(project, "undo_stack", None))


def _check_edit_redo(provided, project, command):
    """Whether there is a change to redo."""
    return bool(project is not None
                and not project_is_locked(project)
                and getattr(project, "redo_stack", None))


def _check_edit_copy(provided, project, command):
    """Whether the action to copy is in the workflow."""
    if project is None:
        return False
    try:
        action_path(project.actions, provided.get("action"))
    except ActionTreeError:
        return False
    return True


def _check_edit_paste(provided, project, command):
    """Whether the clipboard can be pasted at the named (or default) place."""
    if (project is None or project_is_locked(project)
            or not isinstance(
                getattr(project, "clipboard_action", None), dict)):
        return False

    settings = settings_of(command, provided)
    if not settings:
        return True
    if set(settings) not in ({"parent"}, {"under"}, {"above"}):
        return False
    if not str(next(iter(settings.values())) or "").strip():
        return False
    try:
        action_placement_target(project.actions, settings)
    except ActionTreeError:
        return False
    return True


CHECKS = {
    "edit.undo": _check_edit_undo,
    "edit.redo": _check_edit_redo,
    "edit.copy": _check_edit_copy,
    "edit.paste": _check_edit_paste,
}
