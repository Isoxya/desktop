# -*- coding: utf-8 -*-
"""Text helpers shared by the lists, the AI tools and the folder views."""

import re

_NATURAL_PART_RE = re.compile(r"(\d+)")


def natural_sort_key(value):
    """A case-insensitive key that compares digit runs as numbers.

    ``2`` therefore comes before ``10``, while names that are otherwise
    equal fall back to their case-folded spelling so the order is stable.
    """
    text = str(value).casefold()
    parts = _NATURAL_PART_RE.split(text)
    natural = tuple((0, int(part)) if part.isdigit() else (1, part)
                    for part in parts)
    # Compare the natural parts first; the spelling only breaks exact ties,
    # so a name that is a prefix ("a") stays before its extension ("a2").
    return natural, text


def truthy(value):
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)


def whole_number(value, default):
        try:
            number = float(str(value).strip())
        except (TypeError, ValueError):
            return default
        return max(0.0, number)
