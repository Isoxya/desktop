# -*- coding: utf-8 -*-
"""Serializable guard state and typed guard effects.

The concurrency and UI layers only need a small, stable record: the counters
that decide whether the next call is allowed.  Keeping that record here makes
a resume independent of the widgets and keeps the loop from growing another
set of hidden mutable flags.
"""

from dataclasses import dataclass, field, replace
from enum import Enum


GUARD_STATE_VERSION = 1


class GuardEffectType(str, Enum):
    """What a guard wants the loop to do with one call."""

    NONE = "none"
    DROP = "drop"
    ANNOTATE = "annotate"
    INJECT = "inject"
    STOP = "stop"


@dataclass(frozen=True)
class GuardEffect:
    """A deterministic answer from one guard."""

    kind: GuardEffectType = GuardEffectType.NONE
    guard: str = ""
    call: dict | None = None
    reason: str = ""
    notice: str = ""
    receipt: dict = field(default_factory=dict)

    @classmethod
    def none(cls, guard=""):
        return cls(kind=GuardEffectType.NONE, guard=guard)

    @classmethod
    def drop(cls, call, reason="", guard=""):
        return cls(
            kind=GuardEffectType.DROP, guard=guard, call=call,
            reason=str(reason or ""))

    @classmethod
    def annotate(cls, call, notice, guard=""):
        return cls(
            kind=GuardEffectType.ANNOTATE, guard=guard, call=call,
            notice=str(notice or ""))

    @classmethod
    def inject(cls, call, guard=""):
        return cls(kind=GuardEffectType.INJECT, guard=guard, call=call)

    @classmethod
    def stop(cls, reason, receipt=None, guard=""):
        return cls(
            kind=GuardEffectType.STOP, guard=guard, reason=str(reason or ""),
            receipt=dict(receipt or {}))

    @property
    def stopped(self):
        return self.kind is GuardEffectType.STOP

    @property
    def dropped(self):
        return self.kind is GuardEffectType.DROP

    def as_dict(self):
        return {
            "kind": self.kind.value,
            "guard": self.guard,
            "reason": self.reason,
            "notice": self.notice,
            "receipt": dict(self.receipt),
        }


def _text(value):
    return str(value or "")


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _bool(value, default=False):
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on", "enabled")


@dataclass
class GuardState:
    """The guard counters that must survive a resume."""

    repeat_signature: str = ""
    repeat_count: int = 0
    repeat_noted: bool = False

    selector_signature: str = ""
    selector_count: int = 0
    selector: str = ""

    prewrite_active: bool = True
    prewrite_planned: bool = False
    prewrite_overview_used: bool = False
    prewrite_probes: int = 0
    prewrite_restricted: bool = False
    prewrite_plan_note_at: int = -1
    prewrite_probe_note_at: int = -1

    thought_count: int = 0
    thought_since_write: bool = False
    thought_write_count: int = 0
    thought_note_at: int = -1

    transient_count: int = 0
    transient_signature: str = ""
    transient_repeats: int = 0
    transient_failures: int = 0
    transient_noted: bool = False
    transient_note_at: int = -1

    retry_counters: dict = field(default_factory=dict)

    def copy(self):
        return replace(
            self,
            retry_counters=dict(self.retry_counters or {}),
        )

    def to_dict(self):
        return {
            "version": GUARD_STATE_VERSION,
            "repeat_signature": self.repeat_signature,
            "repeat_count": self.repeat_count,
            "repeat_noted": self.repeat_noted,
            "selector_signature": self.selector_signature,
            "selector_count": self.selector_count,
            "selector": self.selector,
            "prewrite_active": self.prewrite_active,
            "prewrite_planned": self.prewrite_planned,
            "prewrite_overview_used": self.prewrite_overview_used,
            "prewrite_probes": self.prewrite_probes,
            "prewrite_restricted": self.prewrite_restricted,
            "prewrite_plan_note_at": self.prewrite_plan_note_at,
            "prewrite_probe_note_at": self.prewrite_probe_note_at,
            "thought_count": self.thought_count,
            "thought_since_write": self.thought_since_write,
            "thought_write_count": self.thought_write_count,
            "thought_note_at": self.thought_note_at,
            "transient_count": self.transient_count,
            "transient_signature": self.transient_signature,
            "transient_repeats": self.transient_repeats,
            "transient_failures": self.transient_failures,
            "transient_noted": self.transient_noted,
            "transient_note_at": self.transient_note_at,
            "retry_counters": dict(self.retry_counters or {}),
        }

    @classmethod
    def from_dict(cls, data):
        if isinstance(data, cls):
            return data.copy()
        data = data if isinstance(data, dict) else {}
        counters = data.get("retry_counters")
        if not isinstance(counters, dict):
            counters = {}
        prewrite_probes = max(0, _int(data.get("prewrite_probes")))
        plan_note_at = _int(data.get("prewrite_plan_note_at"), -1)
        if plan_note_at < 0 and _bool(data.get("prewrite_plan_noted")):
            # Older checkpoints stored only a one-shot flag.  Treat the note
            # as already shown at the current count so resume does not repeat
            # it immediately; the cooldown can arm it again later.
            plan_note_at = prewrite_probes
        probe_note_at = _int(data.get("prewrite_probe_note_at"), -1)
        if probe_note_at < 0 and _bool(data.get("prewrite_probe_noted")):
            probe_note_at = prewrite_probes
        thought_write_count = max(
            0, _int(data.get("thought_write_count")))
        thought_note_at = _int(data.get("thought_note_at"), -1)
        if thought_note_at < 0 and _bool(data.get("thought_noted")):
            thought_note_at = thought_write_count
        transient_count = max(0, _int(data.get("transient_count")))
        transient_noted = _bool(data.get("transient_noted"))
        transient_note_at = _int(data.get("transient_note_at"), -1)
        if transient_note_at < 0 and transient_noted:
            transient_note_at = transient_count
        return cls(
            repeat_signature=_text(data.get("repeat_signature")),
            repeat_count=max(0, _int(data.get("repeat_count"))),
            repeat_noted=_bool(data.get("repeat_noted")),
            selector_signature=_text(data.get("selector_signature")),
            selector_count=max(0, _int(data.get("selector_count"))),
            selector=_text(data.get("selector")),
            prewrite_active=_bool(data.get("prewrite_active"), True),
            prewrite_planned=_bool(data.get("prewrite_planned")),
            prewrite_overview_used=_bool(
                data.get("prewrite_overview_used")),
            prewrite_probes=prewrite_probes,
            prewrite_restricted=_bool(data.get("prewrite_restricted")),
            prewrite_plan_note_at=max(-1, plan_note_at),
            prewrite_probe_note_at=max(-1, probe_note_at),
            thought_count=max(0, _int(data.get("thought_count"))),
            thought_since_write=_bool(data.get("thought_since_write")),
            thought_write_count=thought_write_count,
            thought_note_at=max(-1, thought_note_at),
            transient_count=transient_count,
            transient_signature=_text(data.get("transient_signature")),
            transient_repeats=max(0, _int(data.get("transient_repeats"))),
            transient_failures=max(0, _int(data.get("transient_failures"))),
            transient_noted=transient_noted,
            transient_note_at=max(-1, transient_note_at),
            retry_counters={
                _text(key): max(0, _int(value))
                for key, value in counters.items()
            },
        )


def merge_retry_counter(state, key, increment=1, limit=None):
    """Update one retry counter, optionally capped, and return its new value."""
    key = _text(key)
    if not key:
        return 0
    current = max(0, _int((state.retry_counters or {}).get(key)))
    value = current + max(0, _int(increment))
    if limit is not None:
        value = min(value, max(0, _int(limit)))
    state.retry_counters[key] = value
    return value
