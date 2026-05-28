# -*- coding: utf-8 -*-
"""The project edit commands: undo, redo, save, copy and paste."""

import copy

from webstudio.actions.tree import (
    ActionTreeError, action_path, action_placement_target, strip_action_ids,
)
from webstudio.command_engine.handlers.common import (
    arguments, guard, no_arguments, words_only,
)
from webstudio.command_engine.language import CommandError


def undo_edit(target, tail, context=None):
    """Undo the last action or variable change."""
    no_arguments(tail, "edit\\undo")
    guard(target)
    if not target.undo_stack:
        raise CommandError("There is nothing to undo.")
    if target.perform_undo(announce=False) is False:
        raise CommandError("The last change could not be undone.")
    return "Undid the last change."


def redo_edit(target, tail, context=None):
    """Put back the last change that was undone."""
    no_arguments(tail, "edit\\redo")
    guard(target)
    if not target.redo_stack:
        raise CommandError("There is nothing to redo.")
    if target.perform_redo(announce=False) is False:
        raise CommandError("The last change could not be redone.")
    return "Redid the last change."


def save_edit(target, tail, context=None):
    """Write the project to disk."""
    no_arguments(tail, "edit\\save")
    if target.save_app_state() is False:
        raise CommandError("The project could not be saved.")
    return "Project saved."


def copy_action_to_clipboard(target, tail, context=None):
    """Copy an action and its children to the action clipboard."""
    named, settings = words_only(tail, 1)
    if not named:
        raise CommandError("No action id was given.")
    if settings:
        raise CommandError(
            f"\"{settings[0][0]}\" is not part of this command.")
    _path, action = action_path(target.actions, named[0])
    target.clipboard_action = copy.deepcopy(action)
    name = str(action.get("name") or "the action")
    return f"Copied \"{name}\" to the clipboard."


def paste_action(target, tail, context=None):
    """Paste the copied action at the end, inside a block, or beside one."""
    named, settings = arguments(tail)
    if named:
        raise CommandError(
            f"\"{named[0]}\" is not a placement: write parent=, under= or "
            "above=.")

    values = dict(settings)
    target_list = (context or {}).get("target_list")
    expand = (context or {}).get("expand")
    holder = None

    if values:
        if set(values) not in ({"parent"}, {"under"}, {"above"}):
            raise CommandError(
                "Paste with exactly one of parent=, under= or above=.")
        try:
            placement = action_placement_target(target.actions, values)
        except ActionTreeError as exc:
            raise CommandError(str(exc)) from exc
        if placement[0] == "parent":
            holder = placement[1]
            children = holder.get("children")
            if not isinstance(children, list):
                children = []
                holder["children"] = children
            destination = children
            position = len(children)
        else:
            _kind, destination, position = placement
    else:
        # A row's paste button names the list it belongs to.  With no such
        # context (Ctrl+V from the palette, for example) the top level is the
        # natural append target.
        if isinstance(target_list, list):
            destination = target_list
            holder = expand if isinstance(expand, dict) else None
        else:
            destination = target.actions
        position = len(destination)

    clipboard = target.clipboard_action
    if not isinstance(clipboard, dict):
        raise CommandError("Copy an action first.")

    guard(target)
    target.push_undo_state()
    pasted = copy.deepcopy(clipboard)
    strip_action_ids(pasted)
    destination.insert(position, pasted)
    if isinstance(holder, dict):
        holder["collapsed"] = False
    target.flash_action = pasted
    target.command_changed()
    name = str(pasted.get("name") or "the action")
    return f"Pasted \"{name}\" as {pasted.get('id', '')}."


HANDLERS = {
    "edit/undo": undo_edit,
    "edit/redo": redo_edit,
    "edit/save": save_edit,
    "edit/copy_to_clipboard": copy_action_to_clipboard,
    "edit/paste": paste_action,
}
