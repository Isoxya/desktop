# -*- coding: utf-8 -*-
"""Runtime state snapshots and interruptible sleeps."""

import copy
import time

from webstudio.app.events import VariableChanged, VariablesUpdated

# The worker can update a variable many times inside one loop.  Queue at most
# one full snapshot per short interval; the run finish always sends the final
# state, so skipping intermediate copies cannot leave the UI stale.
NOTIFY_INTERVAL = 0.05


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

def notify_vars(parent_window, runtime_vars, force=False):
    now = time.monotonic()
    last = getattr(parent_window, "_last_notify_time", 0.0)
    if not force and now - last < NOTIFY_INTERVAL:
        parent_window._vars_notify_pending = True
        return
    parent_window._last_notify_time = now
    parent_window._vars_notify_pending = False
    snapshot = snapshot_vars(runtime_vars)
    parent_window.ui_queue.put(VariablesUpdated(snapshot))
    previous = getattr(parent_window, "_last_notified_vars", None)
    if isinstance(previous, dict) and isinstance(snapshot, dict):
        for name, value in snapshot.items():
            old = previous.get(name)
            if old != value:
                parent_window.ui_queue.put(
                    VariableChanged(name, old, value))
        for name, value in previous.items():
            if name not in snapshot:
                parent_window.ui_queue.put(
                    VariableChanged(name, value, None))
    parent_window._last_notified_vars = snapshot


def flush_vars_notification(parent_window, runtime_vars):
    """Send a deferred snapshot when a run or subflow finishes."""
    if getattr(parent_window, "_vars_notify_pending", False):
        notify_vars(parent_window, runtime_vars, force=True)


def interruptible_sleep(parent_window, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if getattr(parent_window, "stop_requested", False):
            return
        time.sleep(min(0.1, max(0.0, end - time.monotonic())))
