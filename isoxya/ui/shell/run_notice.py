# -*- coding: utf-8 -*-
"""Telling the desktop about the run the editor is hosting.

The editor's runs are announced like the project manager's: normally only
when no application window is in front, unless the project enabled an alert
for that outcome.  A run an assistant starts to test an edit is a probe, not
something the user is waiting on, so it stays quiet.
"""

from isoxya.runs.notices import ATTENTION, FAILED, SUCCESS
from isoxya.runs.status import first_line, format_elapsed
from isoxya.secrets import redact_text
from isoxya.settings.success import notify_on_failure, notify_on_success


def _notifier(window):
    if getattr(window, "_test_run_actions", None) is not None:
        return None
    return getattr(window.get_application(), "run_notifier", None)


def _name(window):
    namer = getattr(window, "project_name", None)
    try:
        return str(namer() or "Project") if callable(namer) else "Project"
    except Exception:
        return "Project"


def _force_alert(window, kind):
    """Whether the project asked for this run-end alert even in front."""
    config = getattr(window, "webdriver_config", None)
    if kind == SUCCESS:
        return notify_on_success(config)
    if kind in (FAILED, ATTENTION):
        return notify_on_failure(config)
    return False


def announce_editor_run(window, kind, detail=""):
    """Say that the editor's run reached ``kind`` (see ``runs.notices``)."""
    notifier = _notifier(window)
    if notifier is None:
        return False
    force = _force_alert(window, kind)
    extra = {"force": True} if force else {}
    return notifier.announce_editor_run(
        getattr(window, "run_id", ""), _name(window), kind, detail, **extra)


def withdraw_editor_run(window, run_id=None):
    """The run is working again, so an earlier notice is no longer true.

    ``run_id`` names an earlier run, so a new run can clear the notice of the
    one it replaced.
    """
    notifier = _notifier(window)
    if notifier is not None:
        notifier.withdraw_editor_run(
            getattr(window, "run_id", "") if run_id is None else run_id)


def safe_line(message):
    """The first line of a failure message, with any secret value removed:
    a notice leaves the application."""
    return first_line(redact_text(str(message or "")))


def finished_detail(event):
    """The line for a finished run: how long it took, if that is known."""
    duration = getattr(event, "duration", 0) or 0
    if duration:
        return f"Finished in {format_elapsed(duration)}."
    return "Finished."
