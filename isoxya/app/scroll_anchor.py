# -*- coding: utf-8 -*-
"""Scroll-anchor maths shared by the action list and the variable tree.

A rebuild removes every child, which collapses the scrollable height and
resets the adjustment to zero.  These helpers remember the row that owned the
top of the viewport and its pixel offset, then compute where the replacement
row should put the adjustment.
"""

from collections import namedtuple


ScrollAnchor = namedtuple("ScrollAnchor", "key offset value")


def clamp_scroll(value, lower=0.0, upper=0.0, page_size=0.0):
    """Clamp an adjustment value to the scrollable range."""
    lowest = max(0.0, float(lower))
    highest = max(lowest, float(upper) - max(0.0, float(page_size)))
    return max(lowest, min(float(value), highest))


def capture_anchor(rows, value):
    """Anchor on the first row still visible at ``value``.

    ``rows`` is an ordered sequence of ``(key, top, bottom)`` pixel bounds.
    """
    value = max(0.0, float(value or 0.0))
    for key, top, bottom in rows:
        if float(bottom) > value:
            return ScrollAnchor(
                key=key, offset=float(top) - value, value=value)
    return ScrollAnchor(key="", offset=0.0, value=value)


def restored_value(rows, anchor, lower=0.0, upper=0.0, page_size=0.0):
    """The adjustment that puts the anchored row back at its old offset."""
    if anchor is None:
        return clamp_scroll(0.0, lower, upper, page_size)
    for key, top, _bottom in rows:
        if key == anchor.key:
            return clamp_scroll(
                float(top) - float(anchor.offset),
                lower, upper, page_size)
    return clamp_scroll(anchor.value, lower, upper, page_size)


def capture_host_anchor(host):
    """Capture a window's action-list anchor, when it has one."""
    capture = getattr(host, "_capture_action_scroll_anchor", None)
    return capture() if callable(capture) else None


def restore_host_anchor(host, anchor):
    """Restore a previously captured action-list anchor.

    Returns ``False`` when there is nothing to restore or the host does not
    own a scrollable action list.
    """
    if anchor is None:
        return False
    restore = getattr(host, "_restore_action_scroll_anchor", None)
    if not callable(restore):
        return False
    restore(anchor)
    return True
