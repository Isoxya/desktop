# -*- coding: utf-8 -*-
"""Typed run events and the sinks that receive them.

The agent loop emits events through any object with an ``add(kind, **data)``
method.  ``MemoryEventSink`` and ``HarnessTrace`` keep a redacted in-memory
list; ``JsonlEventSink`` appends redacted JSON lines to a local file with a
hard size cap; ``NullSink`` discards everything.

A sink failure is a diagnostic, never a run failure.  The loop catches it and
tries to record a ``diagnostic`` event; if the sink is broken for every event,
the run continues without a trace.
"""

import json
import os
import time
import uuid
from dataclasses import dataclass, field

from typing import Protocol, runtime_checkable

from isoxya.secrets import redact_value


EVENT_VERSION = 2
REDACTED_FIELD = "***"


@dataclass(frozen=True)
class RunEvent:
    """One typed event in a run trace."""

    seq: int
    kind: str
    at: float
    data: dict = field(default_factory=dict)

    def as_dict(self, run_id=None):
        event = {
            "version": EVENT_VERSION,
            "seq": self.seq,
            "kind": self.kind,
            "at": round(float(self.at), 6),
        }
        if run_id:
            event["run_id"] = str(run_id)
        event.update(self.data)
        return event


@runtime_checkable
class EventSink(Protocol):
    """The only interface the loop needs from a trace."""

    def add(self, kind, **data):
        """Record one event."""


class NullSink:
    """A sink that discards every event."""

    def add(self, kind, **data):
        return None


class MemoryEventSink:
    """A redacted, in-memory event list with an optional size cap.

    The newest ``run_end`` is always retained.  When the cap is reached, the
    oldest non-end event is dropped first.
    """

    def __init__(self, run_id=None, max_events=0):
        self.run_id = str(run_id or uuid.uuid4().hex)
        self.events = []
        self.max_events = max(0, int(max_events or 0))

    @staticmethod
    def _redact(data):
        try:
            return redact_value(data), None
        except Exception as exc:  # pragma: no cover - defensive boundary
            return {"redaction_error": str(exc)}, exc

    def add(self, kind, **data):
        clean, redaction_error = self._redact(dict(data))
        event = {
            "version": EVENT_VERSION,
            "kind": str(kind),
            "time": round(time.time(), 6),
        }
        event.update(clean)
        self.events.append(event)
        if redaction_error is not None:
            self.events.append({
                "version": EVENT_VERSION,
                "kind": "diagnostic",
                "time": round(time.time(), 6),
                "message": "The event could not be redacted.",
                "error": str(redaction_error),
                "failed_kind": str(kind),
            })
        self._enforce_cap()
        return event

    def _enforce_cap(self):
        if not self.max_events:
            return
        while len(self.events) > self.max_events:
            index = 0
            for candidate, event in enumerate(self.events):
                if event.get("kind") != "run_end":
                    index = candidate
                    break
            del self.events[index]

    def as_dict(self):
        return {
            "version": EVENT_VERSION,
            "run_id": self.run_id,
            "events": list(self.events),
        }

    def as_json(self, indent=2):
        return json.dumps(
            self.as_dict(), ensure_ascii=False, indent=indent, default=str)


class JsonlEventSink:
    """Append redacted events to one local JSONL file.

    The cap is enforced after each write by keeping the newest complete lines
    and always keeping the newest ``run_end``.  That bounds disk growth even
    when a single model reply produces an unusually large event.
    """

    def __init__(self, path, run_id=None, max_bytes=5_000_000):
        self.path = str(path)
        self.run_id = str(run_id or uuid.uuid4().hex)
        self.max_bytes = max(1024, int(max_bytes or 0))
        self.seq = 0
        directory = os.path.dirname(os.path.abspath(self.path))
        if directory:
            os.makedirs(directory, exist_ok=True)

    def _event(self, kind, data):
        self.seq += 1
        event = RunEvent(
            seq=self.seq, kind=str(kind), at=time.time(), data=dict(data))
        return event.as_dict(self.run_id)

    def add(self, kind, **data):
        try:
            from isoxya.secrets import redact_value

            clean = redact_value(dict(data))
        except Exception as exc:  # pragma: no cover - defensive boundary
            clean = {"redaction_error": str(exc)}
        event = self._event(kind, clean)
        line = json.dumps(event, ensure_ascii=False, default=str) + "\n"
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write(line)
        self._enforce_cap()
        return event

    def _enforce_cap(self):
        try:
            size = os.path.getsize(self.path)
        except OSError:
            return
        if size <= self.max_bytes:
            return
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                lines = handle.readlines()
        except OSError:
            return
        kept = []
        used = 0
        end_line = None
        for line in reversed(lines):
            if end_line is None and '"kind": "run_end"' in line:
                end_line = line
            cost = len(line.encode("utf-8"))
            if used + cost > self.max_bytes:
                break
            kept.append(line)
            used += cost
        if end_line is not None and end_line not in kept:
            kept.append(end_line)
        kept.reverse()
        tmp = f"{self.path}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as handle:
                handle.writelines(kept)
            os.replace(tmp, self.path)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    def as_events(self):
        events = []
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        events.append(json.loads(line))
                    except ValueError:
                        continue
        except OSError:
            return []
        return events


def safe_add(sink, kind, **data):
    """Add one event, returning the exception instead of raising it."""
    if sink is None:
        return None
    try:
        add = getattr(sink, "add", None)
        if callable(add):
            add(kind, **data)
        elif callable(sink):
            sink(kind, data)
        return None
    except Exception as exc:
        return exc
