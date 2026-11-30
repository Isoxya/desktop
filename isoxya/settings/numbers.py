# -*- coding: utf-8 -*-
"""Shared readers for small project settings.

The project file is hand-editable and older files may hold strings, so every
setting is normalized on read.  Keeping the rules in one place makes a count
or a switch mean the same thing in every form, command and run surface.
"""


def normalize_whole_number(value, default, maximum):
    """A non-negative whole number no larger than ``maximum``."""
    if isinstance(value, bool):
        return default
    try:
        text = str(value).strip()
        if not text:
            return default
        number = int(float(text))
    except (TypeError, ValueError, OverflowError):
        return default
    if float(text) != number or number < 0 or number > maximum:
        return default
    return number


def normalize_boolean(value, default=False):
    """A true/false setting, accepting the usual command-line spellings."""
    if isinstance(value, bool):
        return value
    token = "" if value is None else str(value).strip().lower()
    if token in ("true", "1", "yes", "on", "enable", "enabled"):
        return True
    if token in ("false", "0", "no", "off", "disable", "disabled"):
        return False
    return default
