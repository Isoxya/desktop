# -*- coding: utf-8 -*-
"""A fast copy for project data.

Actions, chat messages and settings are nested dicts and lists of plain
values.  ``copy.deepcopy`` handles every kind of object, which makes it slow
on thousands of such rows, and an undo step or a save copies the whole
project.  :func:`clone_data` copies the plain containers directly and leaves
anything else (a subclass, a secret, a custom object) to ``deepcopy``, so the
result is the same for every type.
"""

import copy

_ATOMS = (str, int, float, bool, type(None))


def clone_data(value):
    """A deep copy of ``value``, fast for plain dicts, lists and scalars."""
    kind = type(value)
    if kind is dict:
        out = {}
        for key, item in value.items():
            out[key] = item if type(item) in _ATOMS else clone_data(item)
        return out
    if kind is list:
        return [item if type(item) in _ATOMS else clone_data(item)
                for item in value]
    if kind in _ATOMS:
        return value
    return copy.deepcopy(value)
