# -*- coding: utf-8 -*-
"""When a flow is worth a desktop notification, and what to say.

A notice is for the moments the user would otherwise miss while the window is
hidden or in the background: a flow started on its own, ended, failed, was
stopped, or is waiting for them.  Ordinary progress is not one.  This module
only decides; the notifier decides whether anyone is looking and sends it.
"""

import hashlib
from dataclasses import dataclass

from webstudio.secrets import redact_text
from webstudio.runs.status import (
    KIND_ATTENTION, KIND_FAILED, KIND_PROMPT, KIND_STOPPED, KIND_SUCCESS,
    describe, first_line, format_elapsed,
)

STARTED = "started"
ATTENTION = "attention"
PROMPT = "prompt"
SUCCESS = "success"
FAILED = "failed"
STOPPED = "stopped"

LOW = "low"
NORMAL = "normal"
HIGH = "high"

_FROM_STATUS = {
    KIND_ATTENTION: ATTENTION,
    KIND_PROMPT: PROMPT,
    KIND_SUCCESS: SUCCESS,
    KIND_FAILED: FAILED,
    KIND_STOPPED: STOPPED,
}

_TITLES = {
    STARTED: "{name} started",
    ATTENTION: "{name} needs your attention",
    PROMPT: "{name} is waiting for your answer",
    SUCCESS: "{name} finished",
    FAILED: "{name} failed",
    STOPPED: "{name} stopped",
}

_URGENCY = {
    STARTED: LOW, SUCCESS: NORMAL, STOPPED: NORMAL,
    ATTENTION: HIGH, PROMPT: HIGH, FAILED: HIGH,
}

# Buttons a notice offers, as the names of the application actions they run.
_BUTTONS = {
    STARTED: ("stop",),
    ATTENTION: ("retry", "skip"),
    PROMPT: ("stop",),
}


@dataclass(frozen=True)
class Notice:
    key: str
    kind: str
    title: str
    body: str
    urgency: str
    buttons: tuple = ()
    path: str = ""


def notice_key(path):
    """One notification slot per project: its latest flow replaces the last.

    The path is hashed because a notification id should be short and free of
    separators the desktop might interpret.
    """
    digest = hashlib.sha1(str(path or "").encode("utf-8")).hexdigest()
    return f"flow-{digest[:16]}"


def make_notice(key, name, kind, detail="", path=""):
    """A notice about the project called ``name``."""
    title = _TITLES[kind].format(name=name or "A flow")
    return Notice(key, kind, title, detail, _URGENCY[kind],
                  _BUTTONS.get(kind, ()) if path else (), path)


def milestone(session):
    """The notable state ``session`` is in now, or ``None``."""
    return _FROM_STATUS.get(describe(session).kind)


def notice_for(session, kind):
    """The notice for ``session`` reaching ``kind``."""
    status = describe(session)
    # A notice leaves the application, so a secret a message quotes is cut.
    reason = first_line(redact_text(str(session.status_text or "")))
    if kind == STARTED:
        detail = f"Started by {session.trigger}."
    elif kind == SUCCESS:
        detail = f"Finished in {format_elapsed(session.elapsed())}."
    elif kind == STOPPED:
        detail = f"Stopped after {format_elapsed(session.elapsed())}."
    elif kind == FAILED:
        detail = reason or "It failed."
    elif kind == ATTENTION:
        detail = f"{reason or 'An action failed.'} Retry or skip it."
    else:
        detail = status.text
    return make_notice(notice_key(session.project_path), session.project_name,
                       kind, detail, session.project_path)


class MilestoneTracker:
    """Reports each notable moment of a run once.

    The registry announces a run on every tick, so what is new has to be told
    from what was already said.  A run that goes back to working (after Retry,
    or once a question is answered) can have the same moment again later.
    """

    def __init__(self):
        self._last = {}
        self._seen = set()

    def advance(self, session):
        """The milestone ``session`` has just reached, or ``None``."""
        run = session.run_id
        first = run not in self._seen
        self._seen.add(run)
        current = milestone(session)
        previous = self._last.get(run)
        self._last[run] = current
        if first and getattr(session, "trigger", "") and current is None:
            return STARTED
        if current is not None and current != previous:
            return current
        return None

    def current(self, session):
        """The milestone ``session`` is in now, without moving on."""
        return self._last.get(session.run_id)

    def forget(self, session):
        self.forget_id(session.run_id)

    def forget_id(self, run_id):
        """Forget a run by id, for when the session itself is gone."""
        self._last.pop(run_id, None)
        self._seen.discard(run_id)
