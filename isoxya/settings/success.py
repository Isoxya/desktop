# -*- coding: utf-8 -*-
"""What a project does after a successful run, and whether it alerts.

The choice and its restart budget live in the project config.  The two alert
switches are also project settings: a flow that runs unattended can ask for a
notification and sound on success or failure without changing the behaviour
of every other project.
"""

from isoxya.settings.numbers import normalize_boolean, normalize_whole_number

SUCCESS_END = "end"
SUCCESS_RESTART = "restart"

SUCCESS_BEHAVIORS = (SUCCESS_END, SUCCESS_RESTART)

SUCCESS_LABELS = {
    SUCCESS_END: "End the run",
    SUCCESS_RESTART: "Restart the run",
}

SUCCESS_DESCRIPTIONS = {
    SUCCESS_END: (
        "Leave run mode, close the run browser, and return to editing."),
    SUCCESS_RESTART: (
        "Start the same run again after it succeeds, until the restart "
        "budget is exhausted."),
}

# Human spellings accepted from a command line or a hand-edited file.
SUCCESS_ALIASES = {
    "end": SUCCESS_END,
    "end run": SUCCESS_END,
    "end the run": SUCCESS_END,
    "finish": SUCCESS_END,
    "return": SUCCESS_END,
    "return to editing": SUCCESS_END,
    "restart": SUCCESS_RESTART,
    "restart run": SUCCESS_RESTART,
    "restart the run": SUCCESS_RESTART,
    "run again": SUCCESS_RESTART,
}

DEFAULT_SUCCESS_MAX_RESTARTS = 1
MAX_SUCCESS_RESTARTS = 100
DEFAULT_SUCCESS_RESTART_WINDOW = 0
MAX_SUCCESS_RESTART_WINDOW = 86400


def normalize_success_behavior(value, default=SUCCESS_END):
    """Return a known success token, or ``default`` for anything else."""
    token = str(value or "").strip().lower()
    if token in SUCCESS_BEHAVIORS:
        return token
    return SUCCESS_ALIASES.get(token, default)


def success_behavior(config=None):
    """The success behavior stored in a project config."""
    if not isinstance(config, dict):
        return SUCCESS_END
    return normalize_success_behavior(
        config.get("on_run_end_success"), SUCCESS_END)


def normalize_success_max_restarts(
        value, default=DEFAULT_SUCCESS_MAX_RESTARTS):
    """How many automatic restarts a successful run may make; 0 is unlimited."""
    return normalize_whole_number(value, default, MAX_SUCCESS_RESTARTS)


def success_max_restarts(config=None):
    """The project's automatic restart count; 0 means unlimited."""
    if not isinstance(config, dict):
        return DEFAULT_SUCCESS_MAX_RESTARTS
    return normalize_success_max_restarts(
        config.get("success_max_restarts"), DEFAULT_SUCCESS_MAX_RESTARTS)


def normalize_success_restart_window(
        value, default=DEFAULT_SUCCESS_RESTART_WINDOW):
    """Seconds from the first restart during which a restart is allowed."""
    return normalize_whole_number(
        value, default, MAX_SUCCESS_RESTART_WINDOW)


def success_restart_window(config=None):
    """The project's restart time limit; 0 means no time limit."""
    if not isinstance(config, dict):
        return DEFAULT_SUCCESS_RESTART_WINDOW
    return normalize_success_restart_window(
        config.get("success_restart_window"),
        DEFAULT_SUCCESS_RESTART_WINDOW)


def normalize_notify_on_success(value, default=False):
    """Whether a successful run should notify and play a sound."""
    return normalize_boolean(value, default)


def notify_on_success(config=None):
    """The project's success alert switch."""
    if not isinstance(config, dict):
        return False
    return normalize_notify_on_success(config.get("notify_on_success"), False)


def normalize_notify_on_failure(value, default=False):
    """Whether a failed run should notify and play a sound."""
    return normalize_boolean(value, default)


def notify_on_failure(config=None):
    """The project's failure alert switch."""
    if not isinstance(config, dict):
        return False
    return normalize_notify_on_failure(config.get("notify_on_failure"), False)


__all__ = [
    "DEFAULT_SUCCESS_MAX_RESTARTS", "DEFAULT_SUCCESS_RESTART_WINDOW",
    "MAX_SUCCESS_RESTARTS", "MAX_SUCCESS_RESTART_WINDOW",
    "SUCCESS_ALIASES", "SUCCESS_BEHAVIORS", "SUCCESS_DESCRIPTIONS",
    "SUCCESS_END", "SUCCESS_LABELS", "SUCCESS_RESTART", "success_behavior",
    "success_max_restarts", "success_restart_window",
    "normalize_success_behavior", "normalize_success_max_restarts",
    "normalize_success_restart_window", "normalize_notify_on_success",
    "normalize_notify_on_failure", "notify_on_failure", "notify_on_success",
]
