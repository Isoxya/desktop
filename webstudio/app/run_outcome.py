# -*- coding: utf-8 -*-
"""Classify how a run ended, without importing GTK.

The editor and the project manager both show the outcome of a run, so they
must agree on what "success", "failed", and "stopped" mean.  This module keeps
that decision headless and testable; the widgets only translate the constants
into CSS classes and text.
"""

RUNNING = "running"
SUCCESS = "success"
FAILED = "failed"
STOPPED = "stopped"

OUTCOMES = (RUNNING, SUCCESS, FAILED, STOPPED)

RUN_CLASSES = {
    RUNNING: "run-running",
    SUCCESS: "run-success",
    FAILED: "run-failed",
    STOPPED: "run-stopped",
}


def class_for_outcome(outcome):
    """The CSS class that paints ``outcome`` on the shared status bar."""
    return RUN_CLASSES.get(str(outcome or "").strip().lower(),
                           RUN_CLASSES[RUNNING])


def outcome_for_finished(*, stopped=False, error=None, status=""):
    """Classify a ``RunFinished`` event.

    A user-requested stop wins over everything else.  A finish that carries an
    error or a ``failed`` status is a failure; only an error-free, non-stopped
    finish is a success.
    """
    if stopped:
        return STOPPED
    if error is not None:
        return FAILED
    if str(status or "").strip().lower() == FAILED:
        return FAILED
    return SUCCESS


def outcome_for_failed_event(*, error=None):
    """A ``RunFailed`` recovery event always counts as a failure."""
    return FAILED


def should_auto_exit(outcome, *, close_after=False):
    """Whether the project manager should leave run mode by itself.

    Only a successful run returns to the project list.  A close request has
    its own path, and failures and stops keep the recovery view on screen.
    """
    return outcome == SUCCESS and not close_after


__all__ = [
    "RUNNING", "SUCCESS", "FAILED", "STOPPED", "OUTCOMES", "RUN_CLASSES",
    "class_for_outcome", "outcome_for_finished", "outcome_for_failed_event",
    "should_auto_exit",
]
