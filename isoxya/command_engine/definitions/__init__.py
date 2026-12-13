# -*- coding: utf-8 -*-
"""The commands the palette knows and what each step of one takes."""

from isoxya.actions.tree import ACTION_PLACEMENT_KEYS
from isoxya.command_engine.definitions import (
    actions, edit, run, settings, subflows, variables,
)

# The kinds of thing commands work on.  Both the singular and the plural are
# understood.
KINDS = {
    "action": "actions", "actions": "actions",
    "variable": "variables", "variables": "variables",
    "edit": "edit", "edits": "edit",
    "setting": "settings", "settings": "settings",
    "subflow": "subflows", "subflows": "subflows",
    "run": "run", "runs": "run",
}

# What each kind is, for the first row of the palette.
KIND_INFO = (
    {"id": "actions",
     "summary": "The workflow: its actions, and what may be done to them."},
    {"id": "variables", "summary": "The variables of the project."},
    {"id": "edit",
     "summary": "Undo, redo, save, and copy or paste workflow actions."},
    {"id": "settings",
     "summary": "The open project's name, lock, browser, automatic runs and "
                "subflow settings."},
    {"id": "subflows",
     "summary": "Make, open, rename or delete this project's subflows, or move actions into one."},
    {"id": "run",
     "summary": "Run the open document, an action, or a block without "
                "changing the project."},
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
    "project_resolution",
    "triggers", "on_run_end_fail", "failure_max_retries",
    "failure_retry_window", "failure_wait", "on_run_end_success",
    "success_max_restarts", "success_restart_window", "notify_on_success",
    "notify_on_failure",
)
PROJECT_SETTING_LABELS = {
    "project_name": "Project name",
    "lock": "Lock editing",
    "browser": "Browser",
    "profile": "Profile",
    "default_selector": "Default selector",
    "project_resolution": "Project resolution",
    "triggers": "Automatic runs",
    "on_run_end_fail": "On run end fail",
    "failure_max_retries": "Maximum automatic retries",
    "failure_retry_window": "Retry time limit",
    "failure_wait": "Wait for a decision",
    "on_run_end_success": "On run end success",
    "success_max_restarts": "Maximum automatic restarts",
    "success_restart_window": "Restart time limit",
    "notify_on_success": "Notify on success",
    "notify_on_failure": "Notify on failure",
}

# Subflows live inside their project, but they also carry metadata only
# meaningful while one is open in the editor.
SUBFLOW_SETTING_KEYS = (
    "subflow_description", "subflow_inputs",
    "subflow_input_description", "subflow_tab_mode",
    "subflow_tab_profile", "subflow_resolution",
)
SUBFLOW_SETTING_LABELS = {
    "subflow_description": "Subflow description",
    "subflow_inputs": "Exposed subflow inputs",
    "subflow_input_description": "Subflow input description",
    "subflow_tab_mode": "Subflow call tab",
    "subflow_tab_profile": "Separate tab profile",
    "subflow_resolution": "Separate tab resolution",
}


def subflow_is_open(project):
    """Whether the editor is showing one of the project's subflows."""
    return str(getattr(project, "editor_context", "") or "") == "subflow"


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
    *run.COMMANDS,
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
