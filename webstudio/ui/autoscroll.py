# -*- coding: utf-8 -*-
"""Pure math for drag-to-edge scrolling (no GTK import)."""

EDGE_ZONE = 48
AUTOSCROLL_INTERVAL_MS = 16
AUTOSCROLL_MAX_STEP = 18


def autoscroll_speed(y, height, edge=EDGE_ZONE,
                     max_step=AUTOSCROLL_MAX_STEP):
    """Pixels per timer tick for a pointer at ``y``, or 0 outside the edges."""
    if height <= 0 or y is None:
        return 0
    y = float(y)
    if y < edge:
        fraction = (edge - y) / edge
        return -max(1.0, fraction * max_step)
    if y > height - edge:
        fraction = (y - (height - edge)) / edge
        return max(1.0, fraction * max_step)
    return 0


def clamped_scroll_value(value, lower, upper, page_size):
    """Clamp an adjustment value to the scrollable range."""
    maximum = max(float(lower), float(upper) - float(page_size))
    return min(max(float(value), float(lower)), maximum)
