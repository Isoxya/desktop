# -*- coding: utf-8 -*-
"""Small helpers for bounded in-memory lists."""


def trim_oldest(entries, limit=1000):
    """Drop the oldest entries and return how many were removed.

    The list is mutated in place so callers keep their reference.
    """
    if not isinstance(entries, list):
        return 0
    overflow = len(entries) - max(0, int(limit))
    if overflow <= 0:
        return 0
    del entries[:overflow]
    return overflow
