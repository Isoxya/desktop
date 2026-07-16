# -*- coding: utf-8 -*-
"""Small static checks for the Python escape hatch.

Trusted mode is the only mode that receives live browser and app objects.
An old project that used ``driver`` is migrated to trusted mode on load; a
new action that names it gets a clear error instead of a bare NameError.
"""

import ast


TRUSTED_NAMES = frozenset({"driver"})


def needs_trusted(code):
    """Whether the code reads one of the objects only trusted mode provides."""
    try:
        tree = ast.parse(str(code or ""))
    except (SyntaxError, ValueError):
        return False
    return any(
        isinstance(node, ast.Name) and node.id in TRUSTED_NAMES
        for node in ast.walk(tree)
    )
