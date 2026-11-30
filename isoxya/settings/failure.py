# -*- coding: utf-8 -*-
"""What a project does when an action fails during a run.

The choice is stored in the project config, so it travels with the project
like the default selector.  The labels live here so the Configure form, the
command palette and the AI settings command all agree.
"""

from isoxya.settings.numbers import normalize_whole_number

FAILURE_ASK = "ask"
FAILURE_END = "end"
FAILURE_SKIP = "skip"
FAILURE_RETRY = "retry"

FAILURE_BEHAVIORS = (
    FAILURE_ASK, FAILURE_END, FAILURE_SKIP, FAILURE_RETRY,
)

FAILURE_LABELS = {
    FAILURE_ASK: "Ask each time",
    FAILURE_END: "End the run",
    FAILURE_SKIP: "Skip the failed action",
    FAILURE_RETRY: "Retry the run",
}

FAILURE_DESCRIPTIONS = {
    FAILURE_ASK: (
        "Keep the run paused and show Retry and Skip so the user decides."),
    FAILURE_END: (
        "Stop the run, close the run browser, and return to editing."),
    FAILURE_SKIP: (
        "Skip the failed top-level action and continue with the next one."),
    FAILURE_RETRY: (
        "Restart the whole run from the beginning, until the retry count or "
        "retry time limit is reached; 0 means unlimited."),
}

# Human spellings accepted from a command line or an older saved file.
FAILURE_ALIASES = {
    "ask": FAILURE_ASK,
    "ask each time": FAILURE_ASK,
    "ask user": FAILURE_ASK,
    "current": FAILURE_ASK,
    "current behavior": FAILURE_ASK,
    "prompt": FAILURE_ASK,
    "end": FAILURE_END,
    "end run": FAILURE_END,
    "end the run": FAILURE_END,
    "stop": FAILURE_END,
    "stop run": FAILURE_END,
    "abort": FAILURE_END,
    "skip": FAILURE_SKIP,
    "skip action": FAILURE_SKIP,
    "skip the failed action": FAILURE_SKIP,
    "continue": FAILURE_SKIP,
    "retry": FAILURE_RETRY,
    "retry run": FAILURE_RETRY,
    "retry the run": FAILURE_RETRY,
    "restart": FAILURE_RETRY,
    "restart run": FAILURE_RETRY,
    "restart the run": FAILURE_RETRY,
}


def normalize_failure_behavior(value, default=FAILURE_ASK):
    """Return a known failure token, or ``default`` for anything else."""
    token = str(value or "").strip().lower()
    if token in FAILURE_BEHAVIORS:
        return token
    return FAILURE_ALIASES.get(token, default)


# How long a run started from the project manager waits for Retry or Skip
# before it ends as failed.  0 waits until the user decides.
MAX_FAILURE_WAIT = 86400

DEFAULT_FAILURE_MAX_RETRIES = 1
MAX_FAILURE_RETRIES = 100
DEFAULT_FAILURE_RETRY_WINDOW = 0
MAX_FAILURE_RETRY_WINDOW = 86400


def normalize_failure_wait(value, default=0):
    """Whole seconds, 0 to a day; ``default`` for anything else."""
    return normalize_whole_number(value, default, MAX_FAILURE_WAIT)


def failure_wait(config=None):
    """Seconds a failed run waits for a decision; 0 waits for ever."""
    if not isinstance(config, dict):
        return 0
    return normalize_failure_wait(config.get("failure_wait"), 0)


def normalize_failure_max_retries(
        value, default=DEFAULT_FAILURE_MAX_RETRIES):
    """How many automatic restarts a failed run may make; 0 is unlimited."""
    return normalize_whole_number(value, default, MAX_FAILURE_RETRIES)


def failure_max_retries(config=None):
    """The project's automatic restart count; 0 means unlimited."""
    if not isinstance(config, dict):
        return DEFAULT_FAILURE_MAX_RETRIES
    return normalize_failure_max_retries(
        config.get("failure_max_retries"), DEFAULT_FAILURE_MAX_RETRIES)


def normalize_failure_retry_window(
        value, default=DEFAULT_FAILURE_RETRY_WINDOW):
    """Seconds from the first failure during which a restart is allowed."""
    return normalize_whole_number(
        value, default, MAX_FAILURE_RETRY_WINDOW)


def failure_retry_window(config=None):
    """The project's restart time limit; 0 means no time limit."""
    if not isinstance(config, dict):
        return DEFAULT_FAILURE_RETRY_WINDOW
    return normalize_failure_retry_window(
        config.get("failure_retry_window"), DEFAULT_FAILURE_RETRY_WINDOW)


def failure_behavior(config=None):
    """The failure behavior stored in a project config."""
    if not isinstance(config, dict):
        return FAILURE_ASK
    return normalize_failure_behavior(
        config.get("on_run_end_fail"), FAILURE_ASK)


__all__ = [
    "DEFAULT_FAILURE_MAX_RETRIES", "DEFAULT_FAILURE_RETRY_WINDOW",
    "MAX_FAILURE_RETRIES", "MAX_FAILURE_RETRY_WINDOW", "MAX_FAILURE_WAIT",
    "failure_max_retries", "failure_retry_window", "failure_wait",
    "normalize_failure_max_retries", "normalize_failure_retry_window",
    "normalize_failure_wait", "FAILURE_ALIASES", "FAILURE_ASK",
    "FAILURE_BEHAVIORS", "FAILURE_DESCRIPTIONS", "FAILURE_END",
    "FAILURE_LABELS", "FAILURE_RETRY", "FAILURE_SKIP", "failure_behavior",
    "normalize_failure_behavior",
]
