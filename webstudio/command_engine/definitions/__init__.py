# -*- coding: utf-8 -*-
"""The commands the palette knows and what each step of one takes."""

from webstudio.actions.tree import ACTION_PLACEMENT_KEYS
from webstudio.command_engine.definitions import (
    actions, edit, settings, subflows, variables,
)

# The kinds of thing commands work on.  Both the singular and the plural are
# understood.
KINDS = {
    "action": "actions", "actions": "actions",
    "variable": "variables", "variables": "variables",
    "edit": "edit", "edits": "edit",
    "setting": "settings", "settings": "settings",
    "subflow": "subflows", "subflows": "subflows",
}

# What each kind is, for the first row of the palette.
KIND_INFO = (
    {"id": "actions",
     "summary": "The workflow: its actions, and what may be done to them."},
    {"id": "variables", "summary": "The variables of the project."},
    {"id": "edit",
     "summary": "Undo, redo, save, and copy or paste workflow actions."},
    {"id": "settings",
     "summary": "The open project's name, lock and browser settings."},
    {"id": "subflows",
     "summary": "Reusable action lists, their inputs and their outputs."},
)

PLACEMENT_LABELS = {
    "parent": "Append inside the block",
    "under": "Insert after the action",
    "above": "Insert before the action",
}

# The project settings a command may change.  These are the same controls the
# Project Settings page offers, so the two paths cannot drift apart.
PROJECT_SETTING_KEYS = (
    "project_name", "lock", "browser", "profile", "verbose_logging",
    "default_selector", "max_loop_iterations", "run_timeout", "run_journal",
)
PROJECT_SETTING_LABELS = {
    "project_name": "Project name",
    "lock": "Lock editing",
    "browser": "Browser",
    "profile": "Profile",
    "verbose_logging": "Verbose logging",
    "default_selector": "Default selector",
    "max_loop_iterations": "Maximum loop iterations",
    "run_timeout": "Run timeout (seconds)",
    "run_journal": "Save run journal",
}

# Every command, in the order the palette shows its kinds.
COMMANDS = [
    *actions.COMMANDS,
    *variables.COMMANDS,
    *edit.COMMANDS,
    *settings.COMMANDS,
    *subflows.COMMANDS,
]


def find_command(command_id):
    """The command with that name, or ``None``."""
    for command in COMMANDS:
        if command["id"] == command_id:
            return command
    return None


def command_steps(command):
    """The steps of a command, in order."""
    return (command.get("params") or {}).get("steps") or []


__all__ = [
    "ACTION_PLACEMENT_KEYS", "COMMANDS", "KINDS", "KIND_INFO",
    "PLACEMENT_LABELS", "PROJECT_SETTING_KEYS", "PROJECT_SETTING_LABELS",
    "command_steps", "find_command",
]
