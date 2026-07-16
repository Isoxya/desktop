# -*- coding: utf-8 -*-
"""Typed messages from a running workflow back to the window.

The worker thread never touches a widget.  It puts one of these immutable
records on the window's queue, and the GTK main loop applies it.  Keeping the
message types explicit means the queue is readable on its own and a new event
cannot be silently ignored by a typo in a string comparison.
"""

from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class Highlight:
    """The action that is about to run."""

    action: dict


@dataclass(frozen=True)
class ActionStarted:
    """A structured record of the action that is about to run.

    ``path`` is the action's position in the workflow.  Top-level actions use
    their index; nested actions can extend it later without changing the
    event's shape.
    """

    index: int
    action: dict
    attempt: int = 1
    path: str = ""
    started_at: float = 0.0


@dataclass(frozen=True)
class ActionFinished:
    """One action finished, successfully or after a handled retry."""

    index: int
    action: dict
    status: str = "success"
    attempt: int = 1
    path: str = ""
    duration: float = 0.0
    error: BaseException | None = None


@dataclass(frozen=True)
class ActionFailed:
    """One action failed and the run is unwinding or waiting for recovery."""

    index: int
    action: dict
    error: BaseException | None = None
    attempt: int = 1
    path: str = ""
    duration: float = 0.0


@dataclass(frozen=True)
class VariableChanged:
    """A variable changed during a run."""

    name: str
    old: Any = None
    new: Any = None


@dataclass(frozen=True)
class RunStarted:
    """A structured record of the run that just started."""

    run_id: str = ""
    action_count: int = 0
    started_at: float = 0.0


@dataclass(frozen=True)
class RunPaused:
    """The run paused or resumed, optionally at a breakpoint or step."""

    paused: bool = True
    reason: str = ""
    path: str = ""
    action: dict | None = None
    depth: int = 0


@dataclass(frozen=True)
class StatusUpdate:
    """A single line for the status bar."""

    text: str


@dataclass(frozen=True)
class VariablesUpdated:
    """A private snapshot of the runtime variables."""

    snapshot: Any


@dataclass(frozen=True)
class UserPrompt:
    """A question the worker needs the user to answer."""

    title: str
    message: str
    callback: Callable[[Any], None]


@dataclass(frozen=True)
class RunFinished:
    """The workflow stopped, successfully or otherwise."""

    message: str
    stopped: bool = False
    run_id: str = ""
    status: str = ""
    duration: float = 0.0
    report_path: str = ""
    error: BaseException | None = None


@dataclass(frozen=True)
class RunFailed:
    """The run stopped on an action and waits for Retry or Skip.

    ``failed_index`` is the top-level action that failed, ``snapshot`` is the
    variables just before that action started, and ``error`` is the structured
    failure.  The window keeps run mode active until the user chooses.
    """

    message: str
    failed_index: int | None = None
    failed_action: dict | None = None
    snapshot: Any = None
    error: BaseException | None = None


UiEvent = (
    Highlight | ActionStarted | ActionFinished | ActionFailed
    | VariableChanged | RunStarted | RunPaused | StatusUpdate
    | VariablesUpdated | UserPrompt | RunFinished | RunFailed
)
