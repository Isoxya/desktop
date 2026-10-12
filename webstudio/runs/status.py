# -*- coding: utf-8 -*-
"""What a run looks like in one line, without any widgets.

The project manager shows each run on its project's card; this decides the
words, the icon and which controls make sense, so the card only has to draw it.
"""

import math
import time
from dataclasses import dataclass

from webstudio.app.run_outcome import FAILED, STOPPED, SUCCESS
from webstudio.runs.session import (
    PHASE_NEEDS_ATTENTION, PHASE_PAUSED, PHASE_STARTING, PHASE_STOPPING,
)

from webstudio.icon_names import Icon

KIND_STARTING = "starting"
KIND_RUNNING = "running"
KIND_PAUSED = "paused"
KIND_STOPPING = "stopping"
KIND_ATTENTION = "attention"
KIND_PROMPT = "prompt"
KIND_SUCCESS = "success"
KIND_FAILED = "failed"
KIND_STOPPED = "stopped"

MAX_MESSAGE = 140


@dataclass(frozen=True)
class RunStatus:
    kind: str
    text: str
    icon: str = ""
    style: str = ""
    spinning: bool = False
    can_pause: bool = False
    paused: bool = False
    can_stop: bool = False
    can_recover: bool = False
    can_answer: bool = False
    finished: bool = False


def format_elapsed(seconds):
    """``0:07``, ``12:05`` or ``1:02:09``."""
    total = max(0, int(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def last_run_time(session, fmt="%H:%M"):
    """The wall-clock time a finished run ended, or an empty string."""
    stamp = getattr(session, "finished_at_wall", None)
    if stamp is None:
        return ""
    return time.strftime(fmt, time.localtime(stamp))


def first_line(text):
    line = str(text or "").strip().splitlines()[0:1]
    line = line[0].strip() if line else ""
    if len(line) > MAX_MESSAGE:
        line = line[:MAX_MESSAGE - 1].rstrip() + "…"
    return line


def describe(session, now=None):
    """The :class:`RunStatus` of ``session`` at ``now``."""
    elapsed = format_elapsed(session.elapsed(now))
    outcome = session.outcome
    if outcome == SUCCESS:
        return RunStatus(
            KIND_SUCCESS, f"Finished · {elapsed}",
            icon=Icon.SUCCESS, style="success", finished=True)
    if outcome == STOPPED:
        return RunStatus(
            KIND_STOPPED, f"Stopped · {elapsed}",
            icon=Icon.STOP, finished=True)
    if outcome == FAILED:
        reason = first_line(session.status_text)
        return RunStatus(
            KIND_FAILED, f"Failed · {reason}" if reason else "Failed",
            icon=Icon.FAILURE, style="error", finished=True)

    if session.pending_prompt is not None:
        return RunStatus(
            KIND_PROMPT, "Waiting for your answer",
            icon=Icon.QUESTION, style="warning",
            can_stop=True, can_answer=True)

    phase = session.phase
    if phase == PHASE_NEEDS_ATTENTION:
        reason = first_line(session.status_text)
        text = f"Failed · {reason}" if reason else "Failed"
        left = session.decision_time_left(now)
        if left is not None:
            text += f" · ends in {format_elapsed(math.ceil(left))}"
        return RunStatus(
            KIND_ATTENTION, text, icon=Icon.WARNING,
            style="warning", can_stop=True, can_recover=True)
    if phase == PHASE_STOPPING:
        return RunStatus(KIND_STOPPING, "Stopping…", spinning=True)
    if phase == PHASE_PAUSED:
        return RunStatus(
            KIND_PAUSED, f"Paused · {elapsed}",
            icon=Icon.PAUSE, can_pause=True,
            paused=True, can_stop=True)
    if phase == PHASE_STARTING:
        return RunStatus(
            KIND_STARTING, "Starting…", spinning=True, can_stop=True)
    action = session.current_action
    text = f"Running · {action} · {elapsed}" if action else (
        f"Running · {elapsed}")
    return RunStatus(
        KIND_RUNNING, text, spinning=True, can_pause=True, can_stop=True)
