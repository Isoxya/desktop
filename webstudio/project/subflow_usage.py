# -*- coding: utf-8 -*-
"""Find the library subflows a workflow calls, including nested calls."""

from webstudio.actions.tree import iter_actions


def used_subflows(actions, subflows):
    """Records of the subflows called by ``actions``, including nested calls.

    The returned list contains each used subflow once.  A subflow that is only
    called by another selected subflow is included too, because the exported
    bundle must carry everything the top-level project needs.
    """
    by_reference = {}
    for item in subflows or []:
        for key in ("id", "name", "path"):
            value = str(item.get(key) or "").strip().lower()
            if value:
                by_reference[value] = item
    used = []
    seen = set()
    pending = [actions or []]
    while pending:
        current = pending.pop()
        for action in iter_actions(current):
            if action.get("name") != "Call_Subflow":
                continue
            reference = str(action.get("subflow") or "").strip().lower()
            record = by_reference.get(reference)
            if record is None:
                continue
            key = str(record.get("path") or record.get("name") or "").lower()
            if key in seen:
                continue
            seen.add(key)
            used.append(record)
            nested = record.get("actions") or []
            if nested:
                pending.append(nested)
    return used
