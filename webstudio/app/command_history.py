# -*- coding: utf-8 -*-
"""Bounds for the in-memory command-history console and undo stacks."""

import sys

MAX_COMMAND_HISTORY = 1000
MAX_UNDO_STATES = 50
# A count cap alone still lets a large project keep dozens of full copies.
# Keep the newest states under this estimated memory budget as well.
MAX_UNDO_BYTES = 256 * 1024 * 1024
UNDO_SIZE_KEY = "_undo_size_bytes"


def batch_undo_needed(batch_depth, already_pushed):
    """Whether a command should push its undo state inside a batch.

    The first command in a batch captures the state before the whole batch;
    later commands must not add another snapshot.  Outside a batch every
    command keeps its own undo step.
    """
    return not batch_depth or not already_pushed


_CONTAINER_TYPES = (dict, list, tuple, set, frozenset)
_CONTAINER_TYPE_SET = frozenset(_CONTAINER_TYPES)
_STRING_OVERHEAD = 49
_BYTES_OVERHEAD = 33
_OBJECT_OVERHEAD = 28


def estimate_state_size(value):
    """Estimate the memory held by one undo snapshot.

    The walk memoises containers so shared sub-trees are counted once.  Scalar
    values (including the many repeated dictionary keys) use a cheap size
    estimate instead of a ``sys.getsizeof`` call and a set entry each, which
    keeps undo snapshots from paying as much as the deep copy itself.  Blob
    bytes are not followed: they live in the blob store and are shared by every
    snapshot.

    The common ``dict``/``list``/``str``/``int`` types are recognised with
    identity checks so the hot loop avoids repeated ``isinstance`` calls.
    Container subclasses such as :class:`VariableList` still fall back to
    ``isinstance`` so their contents are counted too.
    """
    seen = set()
    total = 0
    stack = [value]
    getsizeof = sys.getsizeof
    container_types = _CONTAINER_TYPE_SET
    mark_seen = seen.add
    while stack:
        item = stack.pop()
        item_type = type(item)
        if item_type in container_types:
            identity = id(item)
            if identity in seen:
                continue
            mark_seen(identity)
            total += getsizeof(item)
            if item_type is dict:
                for key, child in item.items():
                    key_type = type(key)
                    if key_type is str:
                        total += len(key) + _STRING_OVERHEAD
                    elif key_type is bytes:
                        total += len(key) + _BYTES_OVERHEAD
                    else:
                        total += _OBJECT_OVERHEAD
                    child_type = type(child)
                    if child_type in container_types:
                        stack.append(child)
                    elif child_type is str:
                        total += len(child) + _STRING_OVERHEAD
                    elif child_type is bytes:
                        total += len(child) + _BYTES_OVERHEAD
                    elif (child_type is int or child_type is bool
                          or child_type is float or child is None):
                        total += _OBJECT_OVERHEAD
                    elif isinstance(child, _CONTAINER_TYPES):
                        stack.append(child)
                    else:
                        total += _OBJECT_OVERHEAD
            else:
                for child in item:
                    child_type = type(child)
                    if child_type in container_types:
                        stack.append(child)
                    elif child_type is str:
                        total += len(child) + _STRING_OVERHEAD
                    elif child_type is bytes:
                        total += len(child) + _BYTES_OVERHEAD
                    elif (child_type is int or child_type is bool
                          or child_type is float or child is None):
                        total += _OBJECT_OVERHEAD
                    elif isinstance(child, _CONTAINER_TYPES):
                        stack.append(child)
                    else:
                        total += _OBJECT_OVERHEAD
        elif item_type is str:
            total += len(item) + _STRING_OVERHEAD
        elif item_type is bytes:
            total += len(item) + _BYTES_OVERHEAD
        elif (item_type is int or item_type is bool
              or item_type is float or item is None):
            total += _OBJECT_OVERHEAD
        elif isinstance(item, _CONTAINER_TYPES):
            # A subclass such as ``VariableList``: count it like a container.
            identity = id(item)
            if identity in seen:
                continue
            mark_seen(identity)
            total += getsizeof(item)
            children = item.values() if isinstance(item, dict) else item
            for child in children:
                child_type = type(child)
                if child_type in container_types:
                    stack.append(child)
                elif child_type is str:
                    total += len(child) + _STRING_OVERHEAD
                elif child_type is bytes:
                    total += len(child) + _BYTES_OVERHEAD
                elif (child_type is int or child_type is bool
                      or child_type is float or child is None):
                    total += _OBJECT_OVERHEAD
                elif isinstance(child, _CONTAINER_TYPES):
                    stack.append(child)
                else:
                    total += _OBJECT_OVERHEAD
        else:
            total += _OBJECT_OVERHEAD
    return total


def trim_command_history(entries, limit=MAX_COMMAND_HISTORY):
    """Drop the oldest entries and return how many were removed.

    The list is mutated in place so callers can keep their reference and
    remove the matching UI rows without rebuilding the whole console.
    """
    if not isinstance(entries, list):
        return 0
    overflow = len(entries) - max(0, int(limit))
    if overflow <= 0:
        return 0
    del entries[:overflow]
    return overflow


def trim_undo_stack(states, limit=MAX_UNDO_STATES,
                    max_bytes=MAX_UNDO_BYTES):
    """Keep only the newest undo states and return how many were dropped.

    Trimming happens after the newest state has been tied to its command
    history row, so the retained states keep their undo correlation.  The
    newest state is always kept, even when a single snapshot exceeds the
    memory budget.
    """
    if not isinstance(states, list):
        return 0
    overflow = len(states) - max(0, int(limit))
    if overflow > 0:
        del states[:overflow]
    else:
        overflow = 0
    if not states or max_bytes is None:
        return overflow

    sizes = []
    total = 0
    for state in states:
        size = state.get(UNDO_SIZE_KEY) if isinstance(state, dict) else None
        if not isinstance(size, int) or size < 0:
            size = estimate_state_size(state)
        sizes.append(size)
        total += size
    while total > max_bytes and len(states) > 1:
        total -= sizes.pop(0)
        del states[0]
        overflow += 1
    return overflow
