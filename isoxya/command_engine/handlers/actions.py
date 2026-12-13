# -*- coding: utf-8 -*-
"""What the action commands do to the workflow."""

import copy

from isoxya.actions.registry import get_spec, validate_action
from isoxya.actions.tree import (
    ActionTreeError, OUT_OF_TREE, action_list, action_path,
    action_placement_target, holds, is_block_action, is_out_of_tree,
    split_action_placement,
)
from isoxya.command_engine.builders import action_with_settings
from isoxya.command_engine.checks.actions import check_action_settings
from isoxya.command_engine.handlers.common import (
    confirm_transient_reuse, guard, settings_only, words_only,
)
from isoxya.command_engine.language import (
    CommandError, read_action_name,
)
from isoxya.command_engine.outcomes import CommandOutcome


def find_action(target, reference):
    """Find an action in the tree, with a way to remove it from its list."""
    wanted = str(reference or "").strip().lstrip("#@")
    try:
        path, action = action_path(target.actions, wanted)
        holding = action_list(target.actions, path)
        index = path[-1] - 1
    except ActionTreeError as exc:
        raise CommandError(f'There is no action with the id "{wanted}".') from exc

    def remove():
        del holding[index]

    return action, remove


def _replace_for_preview(actions, action_id, replacement):
    """Put ``replacement`` where the action with ``action_id`` sits, in a copy."""
    for index, item in enumerate(actions):
        if str(item.get("id") or "") == action_id:
            actions[index] = replacement
            return True
        children = item.get("children")
        if isinstance(children, list) and _replace_for_preview(
                children, action_id, replacement):
            return True
    return False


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
    if (context or {}).get(OUT_OF_TREE):
        # The detached-actions shelf adds actions that are already outside
        # the flow.  Tag them before insertion so they are never briefly part
        # of the execution order, and so one undo removes the whole add.
        action[OUT_OF_TREE] = True
    placement_target = None
    if placement:
        placement_target = action_placement_target(
            target.actions, placement)
    destination = (context or {}).get("target_list")
    if destination is None:
        destination = target.actions

    before_actions = copy.deepcopy(target.actions)
    preview = copy.deepcopy(target.actions)
    preview.append(copy.deepcopy(action))
    guard(target)
    if not confirm_transient_reuse(target, before_actions, preview):
        raise CommandError(
            "The action was not added; the transient value was kept as it is.")
    target.push_undo_state()
    insert_index = (context or {}).get("insert_index")
    if placement_target is None and insert_index is not None:
        try:
            position = int(insert_index)
        except (TypeError, ValueError):
            position = len(destination)
        position = max(0, min(position, len(destination)))
        destination.insert(position, action)
    elif placement_target is None:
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


def execute_action(target, tail, context=None):
    """Build one detached action and ask the caller to run it.

    Nothing is inserted, no id is assigned, and no undo snapshot is taken.
    The AI layer supplies the run request builder because it also owns the
    capability policy and the run-bar waiter.
    """
    name, rest = read_action_name(tail)
    if not name:
        raise CommandError("No action was named.")
    spec = get_spec(name)
    if spec is None:
        raise CommandError(f"There is no action called \"{name}\".")
    if spec.is_block:
        raise CommandError(
            "actions\\execute runs one ordinary action. Use run\\action "
            "for a block or a saved scope.")

    settings, placement = split_action_placement(
        dict(settings_only(rest)))
    if placement:
        raise CommandError(
            "actions\\execute cannot place an action. It is not saved in "
            "the project.")
    check_action_settings(name, settings)

    action = action_with_settings(target, {
        "name": name,
        "children": [] if spec.is_block else None,
        "collapsed": False,
    }, settings)
    problems = validate_action(
        action, variables=getattr(target, "variables", None))
    if problems:
        raise CommandError(" ".join(str(item) for item in problems))

    from isoxya.ai.agent.tools.run import _transient_run_request
    request = _transient_run_request(target, name, action)
    return CommandOutcome(
        message=f"Run \"{name}\" once without saving it.",
        run_request=request,
    )


def edit_action(target, tail, context=None):
    """Change what an action does."""
    named, settings = words_only(tail, 1)
    if not named:
        raise CommandError("No action id was given.")

    action, _remove = find_action(target, named[0])
    name = str(action.get("name") or "")
    check_action_settings(name, settings)

    merged = action_with_settings(target, action, dict(settings))
    before_actions = copy.deepcopy(target.actions)
    preview = copy.deepcopy(target.actions)
    if not _replace_for_preview(
            preview, str(action.get("id") or ""), copy.deepcopy(merged)):
        preview.append(copy.deepcopy(merged))
    guard(target)
    if not confirm_transient_reuse(target, before_actions, preview):
        raise CommandError(
            "The action was not changed; the transient value was kept as it is.")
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

    action, remove = find_action(target, named[0])
    guard(target)
    target.push_undo_state()
    remove()
    target.command_changed()
    return f"Deleted \"{action.get('name', 'the action')}\"."


def pop_action(target, tail, context=None):
    """Tag an action as out of the tree, without moving it or changing its id."""
    named, _settings = words_only(tail, 1)
    if not named:
        raise CommandError("No action id was given.")
    action, _remove = find_action(target, named[0])
    guard(target)
    if is_out_of_tree(action):
        return f'"{action.get("name", "the action")}" is already out of the flow.'
    target.push_undo_state()
    action[OUT_OF_TREE] = True
    target.command_changed()
    return f'Popped "{action.get("name", "the action")}" out of the workflow.'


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
    target.push_undo_state()
    holding = action_list(target.actions, path)
    del holding[path[-1] - 1]
    # Any move into the order makes the action part of it again.
    action.pop(OUT_OF_TREE, None)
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


HANDLERS = {
    "actions/add": add_action,
    "actions/execute": execute_action,
    "actions/edit": edit_action,
    "actions/delete": delete_action,
    "actions/pop": pop_action,
    "actions/parent": parent_action,
    "actions/unparent": unparent_action,
    "actions/move_above": move_action_above,
    "actions/move_under": move_action_under,
}
