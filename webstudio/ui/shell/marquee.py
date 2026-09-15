# -*- coding: utf-8 -*-
"""Ticker maths for a status line that is wider than its viewport.

The status bar can run out of room (many buttons, long provider errors).  When
that happens the text scrolls sideways like a TV news ticker: pause, scroll
once to the end, then start again from the beginning.  The maths is separate
from GTK so the behaviour can be tested without a display.
"""

MARQUEE_SPEED = 36.0  # pixels per second
MARQUEE_PAUSE = 1.4   # seconds before the first move and after the end


def marquee_distance(text_width, view_width):
    """How far the text has to travel, or ``0`` when it already fits."""
    try:
        distance = float(text_width) - float(view_width)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, distance)


def marquee_offset(elapsed, text_width, view_width,
                   speed=MARQUEE_SPEED, pause=MARQUEE_PAUSE):
    """The horizontal offset for ``elapsed`` seconds of scrolling."""
    distance = marquee_distance(text_width, view_width)
    if distance <= 0:
        return 0.0
    try:
        elapsed = max(0.0, float(elapsed))
    except (TypeError, ValueError):
        elapsed = 0.0
    try:
        speed = max(1.0, float(speed))
    except (TypeError, ValueError):
        speed = MARQUEE_SPEED
    try:
        pause = max(0.0, float(pause))
    except (TypeError, ValueError):
        pause = MARQUEE_PAUSE
    travel = distance / speed
    cycle = pause + travel + pause
    phase = elapsed % cycle
    if phase < pause:
        return 0.0
    phase -= pause
    if phase < travel:
        return min(distance, phase * speed)
    return distance


__all__ = [
    "MARQUEE_PAUSE", "MARQUEE_SPEED", "marquee_distance", "marquee_offset",
]
