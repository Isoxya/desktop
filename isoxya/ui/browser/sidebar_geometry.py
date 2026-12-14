# -*- coding: utf-8 -*-
"""Width arithmetic for resizing the attached browser panel."""


def browser_sidebar_max_width(
        split_width, content_min_width, min_width, max_width):
    """The widest the browser can be without squeezing the editor content."""
    available = float(split_width) - float(content_min_width)
    return max(float(min_width), min(float(max_width), available))


def clamp_browser_sidebar_width(requested_width, max_width, min_width):
    """Clamp a drag request between the browser's minimum and available max."""
    return max(float(min_width), min(float(max_width), float(requested_width)))


def browser_sidebar_fraction(width, split_width):
    """Convert a pixel width to OverlaySplitView's 0..1 width fraction."""
    split = float(split_width)
    if split <= 0:
        return 0.0
    return max(0.0, min(1.0, float(width) / split))
