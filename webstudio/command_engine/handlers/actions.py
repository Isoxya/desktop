# -*- coding: utf-8 -*-
"""What the action commands do to the workflow."""

from webstudio.actions.registry import get_spec, validate_action
from webstudio.actions.tree import (
    action_list, action_path, action_placement_target, holds, is_block_action,
    split_action_placement,
)
from webstudio.command_engine.builders import (
    action_with_settings, setting_keys,
)
from webstudio.command_engine.checks.actions import check_action_settings
from webstudio.command_engine.handlers.common import (
    arguments, guard, settings_only, words_only,
)
from webstudio.command_engine.language import (
    CommandError, read_action_name,
)


def add_action(target, tail, context=None):
    """Add an action to the end of the workflow.

    A dialog may name the list it belongs to (the children of a block, for
    example) in the command context; the palette leaves it out and the
    action goes at the top level.
    """
    name, rest = read_action_name(tail)
    if not name:
        raise CommandError("No action was named.")
    spec = get_spec(name)
    if spec is None:
        raise CommandError(f"There is no action called \"{name}\".")

    settings, placement = split_action_placement(
        dict(settings_only(rest)))
    check_action_settings(name, settings)

    action = action_with_settings(target, {
        "name": name,
        "children": [] if spec.is_block else None,
        "collapsed": False,
    }, settings)
    problems = validate_action(
        action, variables=target.variables,
        subflows=getattr(target, "subflows", None))
    if problems:
        raise CommandError(" ".join(problems))

    placement_target = None
    if placement:
        placement_target = action_placement_target(
            target.actions, placement)
    destination = (context or {}).get("target_list")
    if destination is None:
        destination = target.actions

    guard(target)
    target.push_undo_state()
    if placement_target is None:
        destination.append(action)
    elif placement_target[0] == "parent":
        holder = placement_target[1]
        children = holder.get("children")
        if not isinstance(children, list):
            children = []
            holder["children"] = children
        children.append(action)
        holder["collapsed"] = False
    else:
        _kind, destination, position = placement_target
        destination.insert(position, action)
    target.command_changed()                      # assigns the id
    if context is not None:
        context["added_action"] = action
    return f"Added \"{name}\" as {action.get('id', '')}."


def edit_action(target, tail, context=None):
    """Change what an action does."""
    named, settings = words_only(tail, 1)
    if not named:
        raise CommandError("No action id was given.")

    _path, action = action_path(target.actions, named[0])
    name = str(action.get("name") or "")
    check_action_settings(name, settings)

    merged = action_with_settings(target, action, dict(settings))
    problems = validate_action(
        merged, only=setting_keys(name, dict(settings)),
        variables=target.variables,
        subflows=getattr(target, "subflows", None))
    if problems:
        raise CommandError(" ".join(problems))

    guard(target)
    target.push_undo_state()
    # The action keeps its place in the workflow; only its contents change.
    action.clear()
    action.update(merged)
    target.command_changed()
    if context is not None:
        context["edited_action"] = action
    return f"Changed {action.get('id')} ({action.get('name', 'action')})."


def delete_action(target, tail, context=None):
    """Take an action out of the workflow."""
    named, _settings = words_only(tail, 1)
    if not named:
        raise CommandError("No action was named.")

    path, action = action_path(target.actions, named[0])
    guard(target)
    target.push_undo_state()
    holding = action_list(target.actions, path)
    del holding[path[-1] - 1]
    target.command_changed()
    return f"Deleted \"{action.get('name', 'the action')}\"."


def parent_action(target, tail, context=None):
    """Put an action inside a block."""
    named, _settings = words_only(tail, 2)
    if len(named) < 2:
        raise CommandError(
            "Give the id of the action and the id of the block that holds it.")

    child_path, child = action_path(target.actions, named[0])
    _parent_path, parent = action_path(target.actions, named[1])
    if parent is child or holds(child, parent):
        raise CommandError("An action cannot be put inside itself.")
    if not is_block_action(parent):
        raise CommandError(
            f"{named[1]} is not a block, so it cannot hold other actions.")

    guard(target)
    target.push_undo_state()
    holding = action_list(target.actions, child_path)
    del holding[child_path[-1] - 1]
    if not isinstance(parent.get("children"), list):
        parent["children"] = []
    parent["children"].append(child)
    parent["collapsed"] = False
    target.command_changed()
    return f"Put {child.get('id')} inside {parent.get('id')}."


def unparent_action(target, tail, context=None):
    """Take an action out of the one that holds it."""
    named, _settings = words_only(tail, 1)
    if not named:
        raise CommandError("No action was named.")

    path, action = action_path(target.actions, named[0])
    if len(path) < 2:
        raise CommandError("That action is not inside another one.")

    guard(target)
    target.push_undo_state()
    holding = action_list(target.actions, path)
    del holding[path[-1] - 1]
    # It goes out beside the one that held it, not in its place: the block
    # keeps where it was.
    outer = action_list(target.actions, path[:-1])
    position = path[-2] - 1
    outer.insert(min(position + 1, len(outer)), action)
    target.command_changed()
    return f"Took \"{action.get('name', 'the action')}\" out."


def _move_count(named, settings):
    """How many places a move command asks for, one by default."""
    values = dict(settings)
    extra = [key for key, _value in settings if key != "count"]
    if extra:
        raise CommandError(
            f"\"{extra[0]}\" is not part of this command.")
    if len(named) > 2:
        raise CommandError(
            f"\"{named[2]}\" is not part of this command.")
    if len(named) > 1 and "count" in values:
        raise CommandError(
            "Give the count once, either as a word or as count=.")
    raw = values.get("count", named[1] if len(named) > 1 else "1")
    try:
        count = int(str(raw).strip())
    except (TypeError, ValueError):
        raise CommandError(
            f"\"{raw}\" is not a whole number of places.")
    if count < 1:
        raise CommandError("The count must be at least 1.")
    return count


def move_action(target, tail, step, word, context=None):
    """Move an action a number of places up or down among its brothers."""
    named, settings = arguments(tail)
    if not named:
        raise CommandError("No action was named.")
    count = _move_count(named, settings)

    path, action = action_path(target.actions, named[0])
    guard(target)
    holding = action_list(target.actions, path)
    index = path[-1] - 1
    destination = index + step * count
    if destination < 0 or destination >= len(holding):
        distance = "one place" if count == 1 else f"{count} places"
        raise CommandError(
            f"That action cannot move {distance} {word}.")

    target.push_undo_state()
    holding.insert(destination, holding.pop(index))
    target.command_changed()
    distance = "one place" if count == 1 else f"{count} places"
    return (f"Moved \"{action.get('name', 'the action')}\" "
            f"{distance} {word}.")


def move_action_beside(target, tail, place, context=None):
    """Move an action just above or under another one.

    The target says which list the action belongs to: moving it above or
    under an action inside a block also parents it there, and takes it out of
    whatever list held it before.
    """
    named, settings = words_only(tail, 2)
    if settings:
        raise CommandError(
            f"\"{settings[0][0]}\" is not part of this command.")
    if len(named) < 2:
        raise CommandError(
            "Give the action and the action to move it beside.")

    path, action = action_path(target.actions, named[0])
    target_path, target_action = action_path(target.actions, named[1])
    if action is target_action or holds(action, target_action):
        raise CommandError("An action cannot be moved inside itself.")

    guard(target)
    destination = action_list(target.actions, target_path)
    holding = action_list(target.actions, path)
    target.push_undo_state()
    del holding[path[-1] - 1]
    position = destination.index(target_action)
    if place == "under":
        position += 1
    destination.insert(position, action)
    target.command_changed()
    return (f"Moved \"{action.get('name', 'the action')}\" "
            f"{place} \"{target_action.get('name', 'the action')}\".")


def move_action_above(target, tail, context=None):
    """Move an action just above another one."""
    return move_action_beside(target, tail, "above", context=context)


def move_action_under(target, tail, context=None):
    """Move an action just under another one."""
    return move_action_beside(target, tail, "under", context=context)


def move_action_up(target, tail, context=None):
    """Move an action one place up."""
    return move_action(target, tail, -1, "up", context=context)


def move_action_down(target, tail, context=None):
    """Move an action one place down."""
    return move_action(target, tail, 1, "down", context=context)


HANDLERS = {
    "actions/add": add_action,
    "actions/edit": edit_action,
    "actions/delete": delete_action,
    "actions/parent": parent_action,
    "actions/unparent": unparent_action,
    "actions/move_above": move_action_above,
    "actions/move_under": move_action_under,
    "actions/move_up": move_action_up,
    "actions/move_down": move_action_down,
}
