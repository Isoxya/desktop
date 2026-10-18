# -*- coding: utf-8 -*-
"""Action ids, traversal and placement, shared across the application."""

import re

_ACTION_ID_RE = re.compile(r"^a(\d+)$")

# Keys an action holds for the editor's sake: whether its row is folded and
# where its card sits in the graph.  They never change what the action does.
COSMETIC_KEYS = ("collapsed", "graph_pos")
# Everything that is not one of the action's own settings.
STRUCTURAL_KEYS = ("id", "name", "children") + COSMETIC_KEYS

# How an action being added (or pasted) is placed in the workflow.
ACTION_PLACEMENT_KEYS = ("parent", "under", "above")


class ActionTreeError(ValueError):
    """An action reference or insertion point that does not exist."""


def iter_actions(actions):
    """Every action of a workflow, parents before their children."""
    for action in actions or []:
        yield action
        children = action.get("children")
        if isinstance(children, list):
            yield from iter_actions(children)


def ensure_action_ids(actions):
    """Give every action a unique id; missing or duplicate ids get a new one.

    Ids are short and typeable (``a1``, ``a2``...).  New ones count up from
    the highest id already in use, so existing ids never change.
    """
    everything = list(iter_actions(actions))
    top = 0
    for action in everything:
        match = _ACTION_ID_RE.match(str(action.get("id") or ""))
        if match:
            top = max(top, int(match.group(1)))
    seen = set()
    for action in everything:
        action_id = action.get("id")
        if not isinstance(action_id, str) or not action_id or action_id in seen:
            top += 1
            action_id = f"a{top}"
            action["id"] = action_id
        seen.add(action_id)


def strip_action_ids(action):
    """Forget the ids of an action and everything inside it (before pasting a copy)."""
    for item in iter_actions([action]):
        item.pop("id", None)


def action_path(actions, reference):
    """Find an action by its id (``a3``).

    Returns ``(path, action)``: the list of positions that lead to it, and
    the action itself.  Raises :class:`ActionTreeError` when there is no such
    action.
    """
    wanted = str(reference or "").strip().lstrip("#@").lower()
    if not wanted:
        raise ActionTreeError("No action id was given.")

    def walk(items, prefix):
        for index, action in enumerate(items):
            path = prefix + [index + 1]
            yield path, action
            children = action.get("children")
            if isinstance(children, list):
                yield from walk(children, path)

    for path, action in walk(actions or [], []):
        if str(action.get("id", "")).lower() == wanted:
            return path, action
    raise ActionTreeError(f"There is no action with the id \"{reference}\".")


def walk_actions(actions, parent=None, depth=0):
    """Every action of the workflow, with the one that holds it."""
    for action in actions or []:
        yield action, parent, depth
        children = action.get("children")
        if isinstance(children, list):
            yield from walk_actions(children, action, depth + 1)


def is_block_action(action):
    """Whether an action of a workflow holds other actions."""
    # Imported lazily: the registry imports this module while it is loading.
    from webstudio.actions.registry import get_spec
    spec = get_spec(str(action.get("name") or ""))
    if spec is not None:
        return spec.is_block
    return isinstance(action.get("children"), list)


def action_list(actions, path):
    """The list that holds the action at that path."""
    items = actions
    for step in path[:-1]:
        if not isinstance(items, list) or len(items) < step:
            raise ActionTreeError("That action is not there any more.")
        children = items[step - 1].get("children")
        if not isinstance(children, list):
            raise ActionTreeError("That action cannot hold other actions.")
        items = children
    return items


def split_action_placement(settings):
    """Separate action settings from parent=/under=/above= placement keys."""
    values = dict(settings or {})
    placement = {}
    for key in ACTION_PLACEMENT_KEYS:
        if key in values:
            placement[key] = values.pop(key)
    return values, placement


def action_placement_target(actions, placement):
    """Where an added or pasted action goes.

    ``parent`` returns ``("parent", block)`` so the caller can append to the
    block's children.  ``above`` and ``under`` return
    ``("sibling", destination, index)`` for the target's own list.
    """
    if len(placement or {}) != 1:
        raise ActionTreeError("Use only one of parent=, under= or above=.")
    kind, reference = next(iter(placement.items()))
    if kind not in ACTION_PLACEMENT_KEYS:
        raise ActionTreeError(
            f"\"{kind}\" is not a placement. Use parent=, under= or above=.")
    if not str(reference or "").strip():
        raise ActionTreeError(f"Give {kind}= an action id.")

    path, target = action_path(actions, reference)
    if kind == "parent":
        if not is_block_action(target):
            raise ActionTreeError(
                f"{reference} is not a block, so it cannot hold actions.")
        return "parent", target

    destination = action_list(actions, path)
    index = path[-1] - 1
    if kind == "under":
        index += 1
    return "sibling", destination, index


def holds(container, action):
    """Whether an action is somewhere inside another one."""
    children = container.get("children")
    if not isinstance(children, list):
        return False
    return any(child is action or holds(child, action) for child in children)
