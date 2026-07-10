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
class StatusUpdate:
    """A single line for the status bar."""

    text: str


@dataclass(frozen=True)
class JournalMessage:
    """A line for the run-journal view."""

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
    Highlight | StatusUpdate | JournalMessage | VariablesUpdated | UserPrompt
    | RunFinished | RunFailed
)
