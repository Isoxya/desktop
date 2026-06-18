# -*- coding: utf-8 -*-
"""Keyboard shortcuts that do not need a widget to be interpreted."""

# The edit command a Ctrl-key starts.  Copy and paste still need the focused
# action or the destination list, so the window keeps those two branches.
_EDIT_SHORTCUTS = {
    ord("z"): "edit\\undo",
    ord("Z"): "edit\\undo",
    ord("y"): "edit\\redo",
    ord("Y"): "edit\\redo",
    ord("s"): "edit\\save",
    ord("S"): "edit\\save",
}


def edit_command_for_key(keyval, control):
    """Return the edit command for a key press, or ``None``."""
    if not control:
        return None
    return _EDIT_SHORTCUTS.get(keyval)
