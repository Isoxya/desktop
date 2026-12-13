# -*- coding: utf-8 -*-
"""Headless diagnostics and recovery guards for the AI agent harness.

The chat UI owns the conversation, approvals and tool cards.  The pieces on
this module are deliberately independent of GTK so a trace or a failed tool
call can be replayed in a normal unit test.
"""

import hashlib
import json

from isoxya.ai.errors import (
    CATEGORY_BY_CODE, ToolErrorCode, coerce_tool_result, result_category,
)
from isoxya.ai.events import EVENT_VERSION, MemoryEventSink
from isoxya.ai.runtime.guards import GuardState


TRACE_VERSION = EVENT_VERSION

# The second identical failure gets a recovery note.  A third one stops the
# run: by then the same call has failed repeatedly and another round wastes
# the remaining step budget without changing the outcome.
MAX_REPEATED_TOOL_FAILURES = 2

REPEATED_FAILURE_NOTE = (
    "I already tried this exact call and it failed. I should not repeat it "
    "with the same arguments. I should read the error, change the arguments, "
    "use a read or help tool for the exact shape, or ask the user what is "
    "blocking the task."
)

REPEATED_FAILURE_STOP = (
    "I stopped because the same tool call failed repeatedly. The error is "
    "shown above. Change the call or the project state, then try again."
)

SELECTOR_PROBE_LIMIT = 3

# Thought reminders are intentionally less frequent than other recovery notes.
THOUGHT_NUDGE_INTERVAL = 10
THOUGHT_NUDGE_NOTE = (
    "I have made several tool calls without stating what I learned. Before "
    "my next step, I should call `thought` with what I learned, what I will "
    "do next, and why. Before a `browser_read` element probe, I should name "
    "the element, candidate selector or visible text, and the expected match."
)

THOUGHT_REQUIRED_NOTE = (
    "I should call `thought` before my next state-changing command. I should "
    "state what I learned, the exact action or command I will run, why it is "
    "next, and what I expect. The last command ran; I should add the thought "
    "before the next write."
)

THOUGHT_WRITE_TOOLS = frozenset({"run_command"})

PRE_WRITE_PROBE_LIMIT = 5

# A note may be ignored once.  Repeat it only after this many new calls in
# the same stuck phase; pre-write notes use the longer interval below.
NUDGE_REPEAT_CALLS, PRE_WRITE_REPEAT_CALLS = 3, 10

PLAN_FIRST_NOTE = (
    "Before I probe the page, prepare action schemas, or write, I should call "
    "update_plan with the goal, ordered steps, next step, decisions, and the "
    "context I already know. All tools remain available."
)

PLAN_SAVED_NOTE = (
    "I saved the plan. I should continue the task now; the build and browser "
    "tools are available."
)

PRE_WRITE_PROBE_NOTE = (
    "I have used enough probes. I should build the first action now: choose "
    "the first action the task needs, use the target I already probed, and "
    "prepare only that action with one help call if I still need its "
    "settings. Then I should call run_command. A transient actions\\execute "
    "does not count as the first write; I should save an action to make "
    "progress. I may still read if I need to."
)

_PRE_WRITE_READ_TOOLS = frozenset({
    "project",
    "inspect",
    "help",
    "run_log",
    "browser_read",
})

SELECTOR_TOOLS = frozenset({
    "browser_read",
    "run_command",
})

_EXECUTE_COMMAND_IDS = (
    "actions/execute", "actions\\execute",
    "run/action", "run\\action",
    "run/document", "run\\document",
    "run/stop", "run\\stop",
)

def _run_command_lines(call):
    """The command text inside one ``run_command`` call."""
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


def _run_command_is_write(call):
    """Whether a run_command call contains any project write."""
    lines = _run_command_lines(call)
    if not lines:
        return True
    return any(
        not any(text.startswith(prefix) for prefix in _EXECUTE_COMMAND_IDS)
        for text in lines
    )


FAILURE_CATEGORIES = (
    "wrong_action_or_tool",
    "invalid_call",
    "invalid_parameter",
    "stale_project_state",
    "ignored_instruction",
    "destructive_or_duplicate",
    "validation_recovery",
    "truncated_or_empty_response",
    "hallucinated_state",
    "refusal_or_over_explanation",
    "tool_error",
    "denied",
    "cancelled",
    "ok",
)


def merge_notes(first, second):
    """Append a guard notice to an existing one without losing either."""
    return first + "\n\n" + second if first else second


def _positive_int(value, default):
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default


def tool_call_signature(call):
    """A stable identity for one tool call and its arguments.

    The signature intentionally ignores the provider call id: a model that
    retries the same invalid command often invents a new id each round.
    """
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


def tool_result_text(result):
    """The text a tool returned, whether it used a string, dict or result."""
    return coerce_tool_result(result).content


def tool_result_failed(result):
    """Whether a tool result says the call did not succeed."""
    return not coerce_tool_result(result).ok


def tool_result_code(result):
    """The typed code for one result."""
    return coerce_tool_result(result).code


# Only tools that cannot change the project, the browser, or an external
# service may be retried automatically.  Browser dialog accept/dismiss, tab
# actions, frame switches, writes, plans and saved runs stay out of this set.
READ_ONLY_TOOL_NAMES = frozenset({
    "project",
    "inspect",
    "help",
    "run_log",
    "browser_read",
})


def tool_retry_allowed(call, result):
    """Whether a failed read-only tool may run again automatically."""
    result = coerce_tool_result(result)
    if result.ok or not result.retryable:
        return False
    name = str((call or {}).get("name") or "").strip()
    return name in READ_ONLY_TOOL_NAMES


def selector_probe_signature(call):
    """The selector a browser probe used, or ``None`` for other calls."""
    call = call if isinstance(call, dict) else {}
    name = str(call.get("name") or "").strip()
    if name not in SELECTOR_TOOLS:
        return None
    arguments = call.get("arguments")
    if not isinstance(arguments, dict):
        return None
    selector = str(arguments.get("selector") or "").strip()
    if not selector:
        return None
    selector_type = str(
        arguments.get("selector_type") or "css").strip().lower()
    return selector_type + "\0" + selector


def selector_help_question(selector, error=""):
    """The question the agent should ask after repeated probe failures."""
    # The failed probes and their error are already in the chat.  Keep the
    # question itself short and let the user answer the part only they know.
    return (
        f'I could not find a working selector for "{selector}" after three '
        "attempts. What should I target instead?"
    )


class SelectorProbeGuard:
    """Count repeated selector probes so the agent asks for help in time."""

    def __init__(self, limit=SELECTOR_PROBE_LIMIT):
        self.limit = _positive_int(limit, SELECTOR_PROBE_LIMIT)
        self.signature = None
        self.count = 0
        self.selector = ""

    def reset(self):
        self.signature = None
        self.count = 0
        self.selector = ""

    def save_state(self, state):
        state.selector_signature = self.signature or ""
        state.selector_count = self.count
        state.selector = self.selector
        return state

    def restore_state(self, state):
        if not isinstance(state, GuardState):
            return
        self.signature = state.selector_signature or None
        self.count = max(0, int(state.selector_count or 0))
        self.selector = state.selector or ""

    def observe(self, call, result):
        """Return a help record after enough identical selector failures."""
        if not tool_result_failed(result):
            self.reset()
            return None
        signature = selector_probe_signature(call)
        if signature is None:
            return None
        if signature == self.signature:
            self.count += 1
        else:
            self.signature = signature
            self.count = 1
            arguments = call.get("arguments") if isinstance(call, dict) else {}
            self.selector = str(
                (arguments or {}).get("selector") or "").strip()
        if self.count < self.limit:
            return None
        return {
            "selector": self.selector,
            "count": self.count,
            "error": tool_result_text(result),
            "question": selector_help_question(
                self.selector, tool_result_text(result)),
        }


class PreWriteProbeGuard:
    """Nudge a build run to plan and write before surveying.

    The guard is advisory: it never removes a tool and never drops a call.
    It only returns a note that the loop adds to the next model request, so
    the model keeps full freedom to recover from an unexpected probe or
    schema.  The guard only applies when ``run_command`` is available.
    """

    def __init__(self, enabled=True, limit=PRE_WRITE_PROBE_LIMIT,
                 repeat_every=PRE_WRITE_REPEAT_CALLS):
        self.limit = _positive_int(limit, PRE_WRITE_PROBE_LIMIT)
        self.repeat_every = _positive_int(
            repeat_every, PRE_WRITE_REPEAT_CALLS)
        self.enabled = bool(enabled)
        self.active = bool(enabled)
        self.planned = False
        self.overview_used = False
        self.probes = 0
        self.restricted = False
        self.plan_note_at = -1
        self.probe_note_at = -1
        self._note_this_batch = False

    def save_state(self, state):
        state.prewrite_active = self.active
        state.prewrite_planned = self.planned
        state.prewrite_overview_used = self.overview_used
        state.prewrite_probes = self.probes
        state.prewrite_restricted = self.restricted
        state.prewrite_plan_note_at = self.plan_note_at
        state.prewrite_probe_note_at = self.probe_note_at
        return state

    def restore_state(self, state):
        if not isinstance(state, GuardState):
            return
        self.active = bool(state.prewrite_active)
        self.enabled = self.active
        self.planned = bool(state.prewrite_planned)
        self.overview_used = bool(state.prewrite_overview_used)
        self.probes = max(0, int(state.prewrite_probes or 0))
        self.restricted = bool(state.prewrite_restricted)
        self.plan_note_at = int(state.prewrite_plan_note_at)
        self.probe_note_at = int(state.prewrite_probe_note_at)

    def _note_due(self, last):
        return last < 0 or self.probes - last >= self.repeat_every

    def filter_calls(self, calls):
        """Return every call unchanged plus one advisory note."""
        calls = [call for call in (calls or []) if isinstance(call, dict)]
        self._note_this_batch = False
        if not self.active or not calls:
            return calls, None
        note = None
        if not self.planned and self._note_due(self.plan_note_at):
            for call in calls:
                name = str(call.get("name") or "").strip()
                if name in ("update_plan", "thought", "ask_user"):
                    continue
                arguments = call.get("arguments")
                arguments = arguments if isinstance(arguments, dict) else {}
                is_overview = (
                    name == "project"
                    and str(arguments.get("op") or "overview") == "overview")
                if is_overview and not self.overview_used:
                    self.overview_used = True
                    continue
                note = PLAN_FIRST_NOTE
                self.plan_note_at = self.probes
                break
        if (note is None and self.restricted
                and self._note_due(self.probe_note_at)):
            for call in calls:
                name = str(call.get("name") or "").strip()
                if name in _PRE_WRITE_READ_TOOLS:
                    note = PRE_WRITE_PROBE_NOTE
                    self.probe_note_at = self.probes
                    break
        if note is not None:
            self._note_this_batch = True
        return calls, note

    def observe(self, call, result=None):
        """Return the build note after the read budget plus one interval."""
        if not self.active:
            return None
        call = call if isinstance(call, dict) else {}
        name = str(call.get("name") or "").strip()
        if name == "update_plan":
            if not tool_result_failed(result):
                self.planned = True
            return None
        if name == "run_command":
            if _run_command_is_write(call):
                self.active = False
                self.restricted = False
            return None
        if name not in _PRE_WRITE_READ_TOOLS:
            return None
        self.probes += 1
        if self.probes <= self.limit:
            return None
        self.restricted = True
        if self._note_this_batch or not self._note_due(self.probe_note_at):
            return None
        self.probe_note_at = self.probes
        self._note_this_batch = True
        return PRE_WRITE_PROBE_NOTE


def classify_tool_result(result):
    """The historical trace category for a typed tool result."""
    return result_category(result)


NO_PROGRESS_AFTER = 2

NO_PROGRESS_NOTE = (
    "I already ran this exact call and got the same result. Repeating it will "
    "not add information. I should use what I already have, change the query "
    "or tool, or ask the user if I am stuck."
)

REPEATED_READ_NOTE_AFTER = 3
REPEATED_READ_ASK_AFTER = 4

REPEATED_READ_NOTE = (
    "I keep getting the same result even though I changed the probe. Another "
    "similar read is unlikely to help. I should ask the user for the missing "
    "detail, or try a clearly different query, tab, or frame if I know one."
)

REPEATED_READ_STOP = (
    "I could not get a different result. I should stop probing and ask the "
    "user what to target or how to reach it."
)

_NO_PROGRESS_TOOL_NAMES = READ_ONLY_TOOL_NAMES | {"thought"}


class RepeatedSuccessHint:
    """Annotate a successful read repeated with the same unchanged result."""

    def __init__(self, after=NO_PROGRESS_AFTER):
        try:
            self.after = max(2, int(after))
        except (TypeError, ValueError):
            self.after = NO_PROGRESS_AFTER
        self.calls = {}
        self.noted = set()

    def reset(self):
        self.calls.clear()
        self.noted.clear()

    def observe(self, call, result):
        """Return a no-progress note once for an unchanged repeated success."""
        signature = tool_call_signature(call)
        if tool_result_failed(result):
            self.calls.pop(signature, None)
            self.noted.discard(signature)
            return None
        name = str((call or {}).get("name") or "").strip()
        if name not in _NO_PROGRESS_TOOL_NAMES:
            return None
        text = tool_result_text(result)
        digest = hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()
        previous = self.calls.get(signature)
        if previous is not None and previous[1] == digest:
            count = previous[0] + 1
        else:
            count = 1
            self.noted.discard(signature)
        self.calls[signature] = (count, digest)
        if count < self.after or signature in self.noted:
            return None
        self.noted.add(signature)
        return NO_PROGRESS_NOTE


class RepeatFailureGuard:
    """Detect the same failing tool call repeated in consecutive rounds."""

    def __init__(self, limit=MAX_REPEATED_TOOL_FAILURES, note_after=None,
                 stop_after=None):
        note = note_after if note_after is not None else limit
        self.note_after = _positive_int(
            note, MAX_REPEATED_TOOL_FAILURES)
        stop = stop_after if stop_after is not None else self.note_after + 1
        self.stop_after = max(
            self.note_after + 1,
            _positive_int(stop, self.note_after + 1))
        # Kept for callers that still read this name.
        self.limit = self.note_after
        self.signature = None
        self.count = 0
        self.noted = False

    def reset(self):
        self.signature = None
        self.count = 0
        self.noted = False

    def save_state(self, state):
        state.repeat_signature = self.signature or ""
        state.repeat_count = self.count
        state.repeat_noted = self.noted
        return state

    def restore_state(self, state):
        if not isinstance(state, GuardState):
            return
        self.signature = state.repeat_signature or None
        self.count = max(0, int(state.repeat_count or 0))
        self.noted = bool(state.repeat_noted)

    def observe(self, call, result):
        """Return ``note``, ``stop`` or ``None`` after one tool result.

        A successful result, or a different call, resets the guard.  After
        the configured number of identical failures it returns ``note`` once;
        one more identical failure returns ``stop``.
        """
        if not tool_result_failed(result):
            self.reset()
            return None
        signature = tool_call_signature(call)
        if signature == self.signature:
            self.count += 1
        else:
            self.signature = signature
            self.count = 1
            self.noted = False
        if self.count >= self.stop_after:
            return "stop"
        if self.count >= self.note_after and not self.noted:
            self.noted = True
            return "note"
        return None


class ThoughtNudgeGuard:
    """Prompt the model to think out loud after a run of silent tool calls."""

    def __init__(self, limit=THOUGHT_NUDGE_INTERVAL):
        self.limit = _positive_int(limit, THOUGHT_NUDGE_INTERVAL)
        self.count = 0

    def save_state(self, state):
        state.thought_count = self.count
        return state

    def restore_state(self, state):
        if not isinstance(state, GuardState):
            return
        self.count = max(0, int(state.thought_count or 0))

    def observe(self, call):
        """Return a reminder after enough calls without a thought."""
        call = call if isinstance(call, dict) else {}
        name = str(call.get("name") or "").strip()
        if name in ("thought", "ask_user"):
            self.count = 0
            return None
        self.count += 1
        if self.count < self.limit:
            return None
        self.count = 0
        return THOUGHT_NUDGE_NOTE


class ThoughtRequirementGuard:
    """Remind the model to think before a write or browser action.

    The guard is advisory: every call still runs.  When a write has no
    ``thought`` before it, the guard returns a note that the loop adds to the
    next model request.  Reads and the thought itself are untouched.
    """

    def __init__(self, write_tools=None, repeat_every=THOUGHT_NUDGE_INTERVAL):
        self.write_tools = frozenset(
            write_tools if write_tools is not None else THOUGHT_WRITE_TOOLS)
        self.repeat_every = _positive_int(
            repeat_every, THOUGHT_NUDGE_INTERVAL)
        self.thought_since_write = False
        self.write_count = 0
        self.note_at = -1

    def save_state(self, state):
        state.thought_since_write = self.thought_since_write
        state.thought_write_count = self.write_count
        state.thought_note_at = self.note_at
        return state

    def restore_state(self, state):
        if not isinstance(state, GuardState):
            return
        self.thought_since_write = bool(state.thought_since_write)
        self.write_count = max(0, int(state.thought_write_count or 0))
        self.note_at = int(state.thought_note_at)

    def _note_due(self):
        return (self.note_at < 0
                or self.write_count - self.note_at >= self.repeat_every)

    def filter_calls(self, calls):
        """Keep every call and note a write with no thought before it."""
        calls = [call for call in (calls or []) if isinstance(call, dict)]
        if not calls:
            return calls, None
        first_write = None
        for index, call in enumerate(calls):
            name = str(call.get("name") or "").strip()
            if name in self.write_tools:
                first_write = index
                break
        has_thought = any(
            str(call.get("name") or "").strip() == "thought"
            for call in calls)
        if first_write is None:
            if has_thought:
                self.thought_since_write = True
                self.note_at = -1
            return calls, None
        thought_before_write = any(
            str(call.get("name") or "").strip() == "thought"
            for call in calls[:first_write])
        if thought_before_write:
            self.note_at = -1
            return calls, None
        if self.thought_since_write:
            return calls, None

        if has_thought:
            self.thought_since_write = True
        if not self._note_due():
            return calls, None
        self.note_at = self.write_count
        return calls, THOUGHT_REQUIRED_NOTE

    def observe(self, call, result=None):
        """Update the reminder state from a call that actually ran."""
        call = call if isinstance(call, dict) else {}
        name = str(call.get("name") or "").strip()
        if name == "thought":
            self.thought_since_write = not tool_result_failed(result)
            if self.thought_since_write:
                self.note_at = -1
        elif name in self.write_tools:
            self.thought_since_write = False
            self.write_count += 1


def capture_guard_state(failures=None, selectors=None, prewrite=None,
                        thoughts=None, thought_required=None, transient=None,
                        state=None):
    """Copy every guard's counters into one serializable state."""
    state = state.copy() if isinstance(state, GuardState) else GuardState()
    for guard in (failures, selectors, prewrite, thoughts,
                  thought_required, transient):
        save = getattr(guard, "save_state", None)
        if callable(save):
            save(state)
    return state


def restore_guard_state(state, failures=None, selectors=None, prewrite=None,
                        thoughts=None, thought_required=None, transient=None):
    """Restore guard counters from a checkpoint-derived state."""
    state = state if isinstance(state, GuardState) else GuardState.from_dict(
        state)
    for guard in (failures, selectors, prewrite, thoughts,
                  thought_required, transient):
        restore = getattr(guard, "restore_state", None)
        if callable(restore):
            restore(state)
    return state


class HarnessTrace(MemoryEventSink):
    """An in-memory, redacted trace of one agent run.

    Traces stay local unless a caller explicitly writes or shares them.  A
    caller normally passes this object to :func:`run_agent`; the trace then
    records each model request, response, tool result, and run boundary.
    """


# Keep the old names importable while callers move to the typed contract.
__all__ = [
    "CATEGORY_BY_CODE", "GuardState", "HarnessTrace", "PreWriteProbeGuard",
    "RepeatFailureGuard", "RepeatedSuccessHint",
    "SelectorProbeGuard", "ThoughtNudgeGuard", "ThoughtRequirementGuard",
    "ToolErrorCode", "capture_guard_state", "classify_tool_result",
    "coerce_tool_result", "restore_guard_state", "tool_result_code",
    "tool_result_failed", "tool_result_text",
]
