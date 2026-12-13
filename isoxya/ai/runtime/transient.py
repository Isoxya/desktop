# -*- coding: utf-8 -*-
"""Budget and stall detection for transient ``actions/execute`` runs.

A transient execute does not build the program, so it must not become the
default route.  This guard is independent of GTK and the run loop.
"""

import json

from isoxya.ai.errors import coerce_tool_result
from isoxya.ai.runtime.guards import GuardState
from isoxya.ai.runtime.hashing import stable_hash


TRANSIENT_EXECUTE_LIMIT = 8
TRANSIENT_FAILURE_LIMIT = 2
TRANSIENT_REPEAT_LIMIT = 3
TRANSIENT_REPEAT_EVERY = 3

TRANSIENT_EXECUTE_NOTE = (
    "I have used up the transient execute budget. A one-off "
    "`actions\\execute` does not build the program. I should save the action "
    "with `run_command`, inspect the result, or ask the user before executing "
    "again."
)

TRANSIENT_EXECUTE_STOP = (
    "I stopped because transient execution made no progress. The same one-off "
    "action was repeated, or executions kept failing. I should save the "
    "action with `run_command`, fix the command, or ask the user."
)

_EXECUTE_COMMAND_IDS = (
    "actions/execute", "actions\\execute",
    "run/action", "run\\action",
    "run/document", "run\\document",
    "run/stop", "run\\stop",
)

_TRANSIENT_COMMAND_IDS = ("actions/execute", "actions\\execute")


def _command_lines(call):
    arguments = (call or {}).get("arguments")
    arguments = arguments if isinstance(arguments, dict) else {}
    commands = arguments.get("commands")
    if isinstance(commands, str):
        commands = [commands]
    if not isinstance(commands, list):
        commands = []
    lines = []
    for item in commands:
        if isinstance(item, dict):
            lines.append(str(
                item.get("line") or item.get("command_id") or "").strip())
        else:
            lines.append(str(item or "").strip())
    return lines


def _is_write(call):
    lines = _command_lines(call)
    if not lines:
        return True
    return any(
        not any(text.startswith(prefix) for prefix in _EXECUTE_COMMAND_IDS)
        for text in lines
    )


def _has_transient(call):
    return any(
        text.startswith(prefix)
        for text in _command_lines(call)
        for prefix in _TRANSIENT_COMMAND_IDS
    )


def _call_signature(call):
    call = call if isinstance(call, dict) else {}
    name = str(call.get("name") or "").strip()
    arguments = call.get("arguments")
    if not isinstance(arguments, dict):
        arguments = {}
    try:
        payload = json.dumps(
            arguments, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        payload = repr(arguments)
    return name + "\0" + payload


class TransientExecuteGuard:
    """Budget and no-progress detector for one-off execute commands.

    The budget is reset by a write or an ``ask_user`` call.  Repeated
    identical calls with identical results stop the run.
    """

    def __init__(self, limit=TRANSIENT_EXECUTE_LIMIT,
                 failure_limit=TRANSIENT_FAILURE_LIMIT,
                 repeat_limit=TRANSIENT_REPEAT_LIMIT,
                 repeat_every=TRANSIENT_REPEAT_EVERY):
        self.limit = max(1, int(limit or TRANSIENT_EXECUTE_LIMIT))
        self.failure_limit = max(
            1, int(failure_limit or TRANSIENT_FAILURE_LIMIT))
        self.repeat_limit = max(
            2, int(repeat_limit or TRANSIENT_REPEAT_LIMIT))
        try:
            self.repeat_every = max(1, int(repeat_every))
        except (TypeError, ValueError):
            self.repeat_every = TRANSIENT_REPEAT_EVERY
        self.reset()

    def reset(self):
        self.count = 0
        self.signature = None
        self.repeats = 0
        self.failures = 0
        self.noted = False
        self.note_at = -1
        self._note_this_batch = False

    def save_state(self, state):
        state.transient_count = self.count
        state.transient_signature = self.signature or ""
        state.transient_repeats = self.repeats
        state.transient_failures = self.failures
        state.transient_noted = self.noted
        state.transient_note_at = self.note_at
        return state

    def restore_state(self, state):
        if not isinstance(state, GuardState):
            return
        self.count = max(0, int(state.transient_count or 0))
        self.signature = state.transient_signature or None
        self.repeats = max(0, int(state.transient_repeats or 0))
        self.failures = max(0, int(state.transient_failures or 0))
        self.noted = bool(state.transient_noted)
        self.note_at = int(state.transient_note_at)

    def _note_due(self):
        return (self.note_at < 0
                or self.count - self.note_at >= self.repeat_every)

    def filter_calls(self, calls):
        """Keep every call and note a transient execute over budget."""
        calls = [call for call in (calls or []) if isinstance(call, dict)]
        self._note_this_batch = False
        if not calls:
            return calls, None
        note = None
        for call in calls:
            name = str(call.get("name") or "").strip()
            if name == "ask_user" or (
                    name == "run_command" and _is_write(call)):
                self.reset()
            elif (name == "run_command" and _has_transient(call)
                  and self.count >= self.limit and self._note_due()):
                self.noted = True
                self.note_at = self.count
                self._note_this_batch = True
                note = TRANSIENT_EXECUTE_NOTE
        return calls, note

    def observe(self, call, result):
        """Return ``note``, ``stop`` or ``None`` after one tool result."""
        call = call if isinstance(call, dict) else {}
        name = str(call.get("name") or "").strip()
        if name == "ask_user" or (
                name == "run_command" and _is_write(call)):
            self.reset()
            return None
        if name != "run_command" or not _has_transient(call):
            return None

        self.count += 1
        converted = coerce_tool_result(result)
        if not converted.ok:
            self.failures += 1
        else:
            self.failures = 0
        signature = _call_signature(call) + "\0" + stable_hash(
            converted.content)
        if signature == self.signature:
            self.repeats += 1
        else:
            self.signature = signature
            self.repeats = 1
        if (self.failures >= self.failure_limit
                or self.repeats >= self.repeat_limit):
            return "stop"
        if (self.count >= self.limit and not self._note_this_batch
                and self._note_due()):
            self.noted = True
            self.note_at = self.count
            self._note_this_batch = True
            return "note"
        return None
