# -*- coding: utf-8 -*-
"""Bounds for the in-memory command-history console and undo stacks."""

MAX_COMMAND_HISTORY = 1000
MAX_UNDO_STATES = 50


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


def trim_undo_stack(states, limit=MAX_UNDO_STATES):
    """Keep only the newest undo states and return how many were dropped.

    Trimming happens after the newest state has been tied to its command
    history row, so the retained states keep their undo correlation.
    """
    if not isinstance(states, list):
        return 0
    overflow = len(states) - max(0, int(limit))
    if overflow <= 0:
        return 0
    del states[:overflow]
    return overflow
