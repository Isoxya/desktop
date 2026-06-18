# -*- coding: utf-8 -*-
"""Logging, variable snapshots and interruptible sleeps."""

import copy
import time

from webstudio.app.events import VariablesUpdated


def log_verbose(parent_window, msg):
    """Log message only if verbose logging is enabled in settings or if it's an error."""
    config = getattr(parent_window, "webdriver_config", {})
    if config.get("verbose_logging", False) or "ERROR" in msg:
        parent_window.log_message(msg)

def log_ai(parent_window, msg):
    """Always show an AI request and its answer in the log.

    The answer of an AI action is the result of the run, not a debugging
    detail, so it is shown even when verbose logging is off.
    """
    if parent_window is None:
        return
    try:
        parent_window.log_message(f"[AI] {msg}")
    except Exception:
        pass

def preview(text, limit=300):
    """A short, single-line excerpt of a text, for the log."""
    flat = " ".join(str(text or "").split())
    if len(flat) <= limit:
        return flat
    return flat[:limit] + f"… (+{len(flat) - limit} characters)"

def snapshot_vars(runtime_vars):
    """Copy of the variables that is safe to hand to the UI thread.

    A subflow runs with a :class:`RuntimeScope`; the UI should keep showing
    the caller's project variables while it runs, not the subflow's local
    inputs and working values.
    """
    project_snapshot = getattr(runtime_vars, "project_snapshot", None)
    if callable(project_snapshot):
        try:
            return project_snapshot()
        except Exception:
            pass
    snapshot = getattr(runtime_vars, "snapshot", None)
    if callable(snapshot):
        try:
            return snapshot()
        except Exception:
            pass
    try:
        return copy.deepcopy(runtime_vars)
    except Exception:
        return dict(runtime_vars)

def notify_vars(parent_window, runtime_vars):
    parent_window.ui_queue.put(VariablesUpdated(snapshot_vars(runtime_vars)))

def interruptible_sleep(parent_window, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if getattr(parent_window, "stop_requested", False):
            return
        time.sleep(min(0.1, max(0.0, end - time.monotonic())))
