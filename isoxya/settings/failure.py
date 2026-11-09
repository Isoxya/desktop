# -*- coding: utf-8 -*-
"""What a project does when an action fails during a run.

The choice is stored in the project config, so it travels with the project
like the default selector.  The labels live here so the Configure form, the
command palette and the AI settings command all agree.
"""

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
    FAILURE_RETRY: "Retry the failed action",
}

FAILURE_DESCRIPTIONS = {
    FAILURE_ASK: (
        "Keep the run paused and show Retry and Skip so the user decides."),
    FAILURE_END: (
        "Stop the run, close the run browser, and return to editing."),
    FAILURE_SKIP: (
        "Skip the failed top-level action and continue with the next one."),
    FAILURE_RETRY: (
        "Retry the failed action once from the state saved just before it, "
        "then end if it fails again."),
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
    "retry action": FAILURE_RETRY,
    "retry the failed action": FAILURE_RETRY,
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


def normalize_failure_wait(value, default=0):
    """Whole seconds, 0 to a day; ``default`` for anything else."""
    if isinstance(value, bool):
        return default
    try:
        text = str(value).strip()
        if not text:
            return default
        seconds = int(float(text))
    except (TypeError, ValueError, OverflowError):
        return default
    if float(text) != seconds or seconds < 0 or seconds > MAX_FAILURE_WAIT:
        return default
    return seconds


def failure_wait(config=None):
    """Seconds a failed run waits for a decision; 0 waits for ever."""
    if not isinstance(config, dict):
        return 0
    return normalize_failure_wait(config.get("failure_wait"), 0)


def failure_behavior(config=None):
    """The failure behavior stored in a project config."""
    if not isinstance(config, dict):
        return FAILURE_ASK
    return normalize_failure_behavior(
        config.get("on_run_end_fail"), FAILURE_ASK)


__all__ = [
    "MAX_FAILURE_WAIT", "failure_wait", "normalize_failure_wait",
    "FAILURE_ALIASES", "FAILURE_ASK", "FAILURE_BEHAVIORS",
    "FAILURE_DESCRIPTIONS", "FAILURE_END", "FAILURE_LABELS", "FAILURE_RETRY",
    "FAILURE_SKIP", "failure_behavior", "normalize_failure_behavior",
]
