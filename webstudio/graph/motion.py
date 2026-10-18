# -*- coding: utf-8 -*-
"""How far a scroll event moves the graph.

A mouse wheel reports whole notches, a touchpad reports many small
distances in pixels.  Treating both alike makes a touchpad race, so the
two are converted separately.
"""

import math

# Pixels one wheel notch moves the picture.
WHEEL_PAN = 48.0
# Zoom per wheel notch, and per pixel of touchpad movement.
WHEEL_ZOOM = 1.12
TOUCHPAD_ZOOM = 0.01
# A touchpad moves the picture a bit further than the fingers: GTK reports
# small distances, and the unscaled amount feels sluggish.
TOUCHPAD_PAN = 1.6


def pan_distance(delta, wheel):
    """Pixels the picture moves for one scroll ``delta`` on one axis."""
    return delta * (WHEEL_PAN if wheel else TOUCHPAD_PAN)


def zoom_factor(delta, wheel):
    """The zoom change for one scroll ``delta``; scrolling up zooms in."""
    if wheel:
        return WHEEL_ZOOM ** (-delta)
    return math.exp(-delta * TOUCHPAD_ZOOM)
