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
     "summary": "The open project's name, lock, browser and subflow settings."},
    {"id": "subflows",
     "summary": "Make, open, rename or delete this project's subflows, or move actions into one."},
)

PLACEMENT_LABELS = {
    "parent": "Append inside the block",
    "under": "Insert after the action",
    "above": "Insert before the action",
}

# The project settings a command may change.  These are the same controls the
# Configure view offers, so the two paths cannot drift apart.
PROJECT_SETTING_KEYS = (
    "project_name", "lock", "browser", "profile", "default_selector",
    "on_run_end_fail", "failure_wait",
)
PROJECT_SETTING_LABELS = {
    "project_name": "Project name",
    "lock": "Lock editing",
    "browser": "Browser",
    "profile": "Profile",
    "default_selector": "Default selector",
    "on_run_end_fail": "On run end fail",
    "failure_wait": "Wait for a decision",
}

# Subflow projects are ordinary project files, but they also carry metadata
# only meaningful while one is open in the editor.
SUBFLOW_SETTING_KEYS = (
    "subflow_description", "subflow_protected", "subflow_inputs",
    "subflow_input_description", "subflow_tab_mode",
    "subflow_tab_profile",
)
SUBFLOW_SETTING_LABELS = {
    "subflow_description": "Subflow description",
    "subflow_protected": "Protect subflow",
    "subflow_inputs": "Exposed subflow inputs",
    "subflow_input_description": "Subflow input description",
    "subflow_tab_mode": "Subflow call tab",
    "subflow_tab_profile": "Separate tab profile",
}


def subflow_is_open(project):
    """Whether the editor is showing a library subflow.

    The context records an explicit switch, while the path also covers a
    library project loaded directly.  Keeping both means ``settings\\set`` and
    the palette agree even when only one of them is available.
    """
    if str(getattr(project, "editor_context", "") or "") == "subflow":
        return True
    from webstudio.project.subflows import is_library_path

    return is_library_path(getattr(project, "state_file_path", None))


def setting_keys_for(project):
    """The settings ``settings\\set`` accepts for the open project."""
    keys = list(PROJECT_SETTING_KEYS)
    if subflow_is_open(project):
        # Browser and project-profile choices belong to the calling project.
        # A subflow only gets its own separate-tab profile setting.
        keys = [key for key in keys if key not in ("browser", "profile")]
        keys.extend(SUBFLOW_SETTING_KEYS)
    return tuple(keys)


def setting_labels_for(project):
    """The setting labels the palette shows for the open project."""
    labels = dict(PROJECT_SETTING_LABELS)
    if subflow_is_open(project):
        labels.update(SUBFLOW_SETTING_LABELS)
    return labels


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
    "SUBFLOW_SETTING_KEYS", "SUBFLOW_SETTING_LABELS",
    "command_steps", "find_command", "setting_keys_for", "setting_labels_for",
    "subflow_is_open",
]
