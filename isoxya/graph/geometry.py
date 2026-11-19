# -*- coding: utf-8 -*-
"""Finite geometry helpers shared by layout, persistence and painting."""

import math

MAX_COORD = 1_000_000.0
MAX_SURFACE_DIM = 16_384


def finite_number(value):
    """A finite float within the allowed coordinate range, or ``None``.

    Booleans are deliberately rejected: ``True`` is a number in Python but a
    nonsensical canvas coordinate.  ``NaN``, infinities, strings, huge values
    and objects with a losing ``__float__`` all return ``None``.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(result) or abs(result) > MAX_COORD:
        return None
    return result


def finite_point(value):
    """A validated ``(x, y)`` pair, or ``None``."""
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    x = finite_number(value[0])
    y = finite_number(value[1])
    if x is None or y is None:
        return None
    return x, y


def finite_size(value):
    """A validated, positive ``(width, height)`` pair, or ``None``."""
    point = finite_point(value)
    if point is None:
        return None
    if point[0] <= 0 or point[1] <= 0:
        return None
    return point


def finite_scale(value, low=0.08, high=3.0):
    """A finite, sane zoom scale, or ``None``."""
    number = finite_number(value)
    if number is None or number <= 0:
        return None
    return min(high, max(low, number))


def valid_surface_dimension(value):
    """A finite Cairo surface dimension clamped to a safe size."""
    number = finite_number(value)
    if number is None or number <= 0:
        return 0
    return min(int(number), MAX_SURFACE_DIM)
