# -*- coding: utf-8 -*-
"""A cheap model of what the action list currently renders.

Commands change one action at a time, but the editor used to rebuild every
row.  Comparing a per-action signature and the depth-first id order lets the
panel update just the row that changed and fall back to a full rebuild for
moves or structural changes.
"""

from collections import namedtuple


RenderDiff = namedtuple(
    "RenderDiff", "added removed edited structure_changed")


def action_signature(action):
    """The action's own settings, without its children's contents.

    ``repr`` of plain data depends only on its content, and is several times
    faster than encoding JSON, which matters because every edit compares the
    signature of every action in the project.
    """
    payload = dict(action) if isinstance(action, dict) else {}
    payload.pop("graph_pos", None)
    has_children = isinstance(payload.pop("children", None), list)
    return repr(payload) + ("+" if has_children else "-")


def render_state(actions):
    """Per-action signatures plus the depth-first order of action ids."""
    nodes = {}
    sequence = []

    def walk(items, parent_id):
        for action in items or []:
            if not isinstance(action, dict):
                continue
            action_id = str(action.get("id") or "")
            if not action_id:
                continue
            nodes[action_id] = {
                "parent": parent_id,
                "signature": action_signature(action),
            }
            sequence.append(action_id)
            children = action.get("children")
            if isinstance(children, list):
                walk(children, action_id)

    walk(actions, "")
    return {"nodes": nodes, "sequence": sequence}


def diff_render_state(before, after):
    """What changed between two :func:`render_state` snapshots."""
    before = before or {"nodes": {}, "sequence": []}
    after = after or {"nodes": {}, "sequence": []}
    before_nodes = before.get("nodes") or {}
    after_nodes = after.get("nodes") or {}
    before_sequence = list(before.get("sequence") or [])
    after_sequence = list(after.get("sequence") or [])
    before_ids = set(before_nodes)
    after_ids = set(after_nodes)
    added = [action_id for action_id in after_sequence
             if action_id not in before_ids]
    removed = [action_id for action_id in before_sequence
               if action_id not in after_ids]
    common = [action_id for action_id in before_sequence
              if action_id in after_ids]
    remaining_before = [action_id for action_id in before_sequence
                        if action_id in after_ids]
    remaining_after = [action_id for action_id in after_sequence
                       if action_id in before_ids]
    # A single insertion or removal changes one side only; a move changes
    # both relative orders.
    structure_changed = (
        remaining_before != after_sequence
        and remaining_after != before_sequence)
    if not structure_changed:
        for action_id in common:
            if (before_nodes[action_id].get("parent")
                    != after_nodes[action_id].get("parent")):
                structure_changed = True
                break
    edited = [
        action_id for action_id in common
        if (before_nodes[action_id].get("signature")
            != after_nodes[action_id].get("signature"))
    ]
    return RenderDiff(
        added=added, removed=removed, edited=edited,
        structure_changed=structure_changed)
