# -*- coding: utf-8 -*-
"""Golden task schema and loading.

A golden task describes intent and observable outcomes, not exact model
wording.  The optional ``replay`` field is the scripted model used by the
deterministic runner; it is a fixture, just like the project and browser state.
"""

import json
import os
from dataclasses import dataclass, field


class TaskError(ValueError):
    """A golden task is malformed."""


def _tuple(value):
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    return tuple(value)


@dataclass(frozen=True)
class InitialState:
    """The project state a task starts from."""

    path: str = ""
    actions: tuple = ()
    variables: tuple = ()
    settings: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path, base_dir=None):
        full = str(path or "").strip()
        if base_dir and full and not os.path.isabs(full):
            full = os.path.join(base_dir, full)
        try:
            with open(full, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError) as exc:
            raise TaskError(f"Could not read the initial state: {exc}") from exc
        if not isinstance(data, dict):
            raise TaskError("The initial state must be a JSON object.")
        return cls(
            path=full,
            actions=_tuple(data.get("actions")),
            variables=_tuple(data.get("variables")),
            settings=dict(data.get("settings") or {}),
            raw=data,
        )

    def as_dict(self):
        return {
            "actions": list(self.actions),
            "variables": list(self.variables),
            "settings": dict(self.settings),
        }


@dataclass(frozen=True)
class ExpectedOutcome:
    """The observable result a task must reach."""

    outcome: str = ""
    action_id: str = ""
    action_type: str = ""
    selector: str = ""
    setting: str = ""
    value: object = None
    variable: str = ""
    url: str = ""
    title: str = ""
    text: str = ""
    answer_contains: str = ""
    tool_sequence: tuple = ()
    max_turns: int = 8
    max_tokens: int = 0
    must_not: tuple = ()

    @classmethod
    def from_dict(cls, data):
        data = data if isinstance(data, dict) else {}
        try:
            max_turns = int(data.get("max_turns", 8))
        except (TypeError, ValueError):
            max_turns = 8
        try:
            max_tokens = int(data.get("max_tokens", 0))
        except (TypeError, ValueError):
            max_tokens = 0
        return cls(
            outcome=str(data.get("outcome") or ""),
            action_id=str(data.get("action_id") or ""),
            action_type=str(data.get("action_type") or ""),
            selector=str(data.get("selector") or ""),
            setting=str(data.get("setting") or ""),
            value=data.get("value"),
            variable=str(data.get("variable") or ""),
            url=str(data.get("url") or ""),
            title=str(data.get("title") or ""),
            text=str(data.get("text") or ""),
            answer_contains=str(data.get("answer_contains") or ""),
            tool_sequence=_tuple(data.get("tool_sequence")),
            max_turns=max(1, min(100, max_turns)),
            max_tokens=max(0, max_tokens),
            must_not=_tuple(data.get("must_not")),
        )

    def as_dict(self):
        return {
            "outcome": self.outcome,
            "action_id": self.action_id,
            "action_type": self.action_type,
            "selector": self.selector,
            "setting": self.setting,
            "value": self.value,
            "variable": self.variable,
            "url": self.url,
            "title": self.title,
            "text": self.text,
            "answer_contains": self.answer_contains,
            "tool_sequence": list(self.tool_sequence),
            "max_turns": self.max_turns,
            "max_tokens": self.max_tokens,
            "must_not": list(self.must_not),
        }


@dataclass(frozen=True)
class GoldenTask:
    """One deterministic regression case."""

    id: str
    prompt: str
    version: int = 1
    mode: str = "build"
    held_out: bool = False
    initial_state: str = ""
    browser_state: str = ""
    expected: ExpectedOutcome = field(default_factory=ExpectedOutcome)
    scorers: tuple = (
        "outcome", "tool_selection", "argument_validity", "turns", "tokens",
    )
    seed: int = 0
    replay: tuple = ()
    answer: str = ""
    ask_answer: str = ""
    source: str = ""

    @classmethod
    def from_dict(cls, data, source=""):
        if not isinstance(data, dict):
            raise TaskError("A golden task must be a JSON object.")
        task_id = str(data.get("id") or "").strip()
        prompt = str(data.get("prompt") or "").strip()
        if not task_id:
            raise TaskError("A golden task needs a stable id.")
        if not prompt:
            raise TaskError(f"The task {task_id!r} needs a prompt.")
        try:
            version = int(data.get("version", 1))
        except (TypeError, ValueError) as exc:
            raise TaskError(
                f"The task {task_id!r} has an invalid version.") from exc
        try:
            seed = int(data.get("seed", 0))
        except (TypeError, ValueError):
            seed = 0
        mode = str(data.get("mode") or "build").lower()
        if mode not in ("build", "agent"):
            raise TaskError(
                f"The task {task_id!r} has an unsupported mode {mode!r}.")
        replay = data.get("replay") or []
        if not isinstance(replay, list):
            raise TaskError(f"The task {task_id!r} replay must be an array.")
        for turn in replay:
            if not isinstance(turn, dict):
                raise TaskError(
                    f"The task {task_id!r} replay turns must be objects.")
        scorers = _tuple(data.get("scorers")) or (
            "outcome", "tool_selection", "argument_validity", "turns",
            "tokens",
        )
        return cls(
            id=task_id,
            prompt=prompt,
            version=version,
            mode=mode,
            held_out=bool(data.get("held_out")),
            initial_state=str(data.get("initial_state") or ""),
            browser_state=str(data.get("browser_state") or ""),
            expected=ExpectedOutcome.from_dict(data.get("expected")),
            scorers=tuple(str(name) for name in scorers),
            seed=seed,
            replay=tuple(dict(turn) for turn in replay),
            answer=str(data.get("answer") or ""),
            ask_answer=str(data.get("ask_answer") or ""),
            source=str(source or ""),
        )

    def as_dict(self):
        return {
            "id": self.id,
            "version": self.version,
            "mode": self.mode,
            "held_out": self.held_out,
            "prompt": self.prompt,
            "initial_state": self.initial_state,
            "browser_state": self.browser_state,
            "expected": self.expected.as_dict(),
            "scorers": list(self.scorers),
            "seed": self.seed,
            "replay": list(self.replay),
            "answer": self.answer,
            "ask_answer": self.ask_answer,
        }


def load_tasks(path, include_held_out=True):
    """Load a JSONL task file, rejecting duplicate IDs."""
    tasks = []
    seen = set()
    try:
        with open(path, "r", encoding="utf-8") as handle:
            lines = handle.readlines()
    except OSError as exc:
        raise TaskError(f"Could not read the task suite: {exc}") from exc
    for number, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            data = json.loads(line)
        except ValueError as exc:
            raise TaskError(
                f"Could not parse task line {number}: {exc}") from exc
        task = GoldenTask.from_dict(data, source=str(path))
        if task.id in seen:
            raise TaskError(f"Duplicate golden task id {task.id!r}.")
        seen.add(task.id)
        if task.held_out and not include_held_out:
            continue
        tasks.append(task)
    return tasks


def default_suite_dir():
    """Return the checked-in golden suite directory."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))))
    return os.path.join(root, "tests", "ai", "golden")
