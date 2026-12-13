# -*- coding: utf-8 -*-
"""A durable envelope for :class:`~isoxya.ai.runtime.guards.GuardState`.

The checkpoint is intentionally a plain JSON document.  The project's normal
chat checkpoint can store it beside the unfinished run, and a resume can hand
the state back to ``run_agent`` without replaying any guard notes.
"""

from dataclasses import dataclass, field
import json
import os
import time

from isoxya.ai.runtime.guards import GUARD_STATE_VERSION, GuardState
from isoxya.utils.files import atomic_write_text


CHECKPOINT_VERSION = 1


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class GuardCheckpoint:
    """One serializable guard checkpoint."""

    state: GuardState = field(default_factory=GuardState)
    run_id: str = ""
    saved_at: float = field(default_factory=time.time)
    version: int = CHECKPOINT_VERSION
    state_version: int = GUARD_STATE_VERSION

    def to_dict(self):
        return {
            "version": self.version,
            "state_version": self.state_version,
            "run_id": str(self.run_id or ""),
            "saved_at": float(self.saved_at or 0.0),
            "state": self.state.to_dict(),
        }

    @classmethod
    def from_dict(cls, data):
        if isinstance(data, cls):
            return data
        data = data if isinstance(data, dict) else {}
        return cls(
            state=GuardState.from_dict(data.get("state")),
            run_id=str(data.get("run_id") or ""),
            saved_at=_float(data.get("saved_at"), 0.0),
            version=_int(data.get("version"), CHECKPOINT_VERSION),
            state_version=_int(
                data.get("state_version"), GUARD_STATE_VERSION),
        )

    def dumps(self):
        return json.dumps(
            self.to_dict(), ensure_ascii=False, sort_keys=True)

    @classmethod
    def loads(cls, text):
        if isinstance(text, bytes):
            text = text.decode("utf-8")
        try:
            data = json.loads(str(text or "{}"))
        except (TypeError, ValueError):
            data = {}
        return cls.from_dict(data)

    def save(self, path):
        """Write the checkpoint atomically, returning the path."""
        path = os.fspath(path)
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        atomic_write_text(path, self.dumps())
        return path

    @classmethod
    def load(cls, path):
        """Read a checkpoint, or return ``None`` when it is unusable."""
        try:
            with open(os.fspath(path), encoding="utf-8") as stream:
                return cls.loads(stream.read())
        except (OSError, TypeError, ValueError):
            return None


def checkpoint_for(state, run_id="", saved_at=None):
    """Build a checkpoint around a state, accepting a mapping too."""
    state = state if isinstance(state, GuardState) else GuardState.from_dict(
        state)
    return GuardCheckpoint(
        state=state.copy(),
        run_id=str(run_id or ""),
        saved_at=time.time() if saved_at is None else float(saved_at),
    )
