# -*- coding: utf-8 -*-
"""Execute golden tasks through the real agent loop.

The runner is headless: the model is a script, the project is a dictionary,
and the browser is :class:`~isoxya.ai.eval.fake_browser.FakeBrowser`.  The
loop, guards, result coercion, and trace are the same production code paths.
"""

import time
from dataclasses import dataclass, field

from isoxya.ai.agent.loop import run_agent
from isoxya.ai.agent.tools.specs import tool_specs
from isoxya.ai.eval.environment import EvalEnvironment
from isoxya.ai.eval.replay import ReplayModel
from isoxya.ai.eval.scorers import score_task
from isoxya.ai.harness import HarnessTrace
from isoxya.ai.runtime.config import Budget, GuardPolicy, RuntimePolicy


@dataclass
class TaskRun:
    """The result of one golden task."""

    id: str
    passed: bool
    scores: dict = field(default_factory=dict)
    observation: dict = field(default_factory=dict)
    result: dict = field(default_factory=dict)
    error: str = ""
    turns: int = 0
    tokens: int = 0
    tool_calls: list = field(default_factory=list)
    events: list = field(default_factory=list)
    duration_ms: int = 0
    held_out: bool = False
    version: int = 1

    def failures(self):
        return [
            name for name, score in self.scores.items()
            if not bool((score or {}).get("passed"))
        ]

    def as_dict(self):
        return {
            "id": self.id,
            "version": self.version,
            "held_out": self.held_out,
            "passed": self.passed,
            "failures": self.failures(),
            "scores": {
                name: dict(score) for name, score in self.scores.items()
            },
            "turns": self.turns,
            "tokens": self.tokens,
            "tool_calls": list(self.tool_calls),
            "duration_ms": self.duration_ms,
            "error": self.error,
            "result": {
                "content": str((self.result or {}).get("content") or ""),
                "cancelled": bool(
                    (self.result or {}).get("cancelled")),
            },
        }


def _event_summary(events):
    summary = []
    for event in events or []:
        kind = str(event.get("kind") or "")
        item = {
            "kind": kind,
            "code": event.get("code"),
            "category": event.get("category"),
            "reason": event.get("reason"),
            "used": event.get("used") or event.get("tokens"),
        }
        summary.append({key: value for key, value in item.items()
                        if value is not None})
    return summary


def _tokens_from_events(events):
    """Sum the provider token counts recorded on model responses."""
    total = 0
    for event in events or []:
        if str(event.get("kind") or "") != "model_response":
            continue
        try:
            total += int(event.get("used") or event.get("tokens") or 0)
        except (TypeError, ValueError):
            continue
    return total


def run_task(task, suite_dir=None):
    """Run one task through the real loop with fixture tools."""
    started = time.perf_counter()
    env = EvalEnvironment(task, suite_dir)
    replay = ReplayModel(task.replay, task.seed)
    trace = HarnessTrace(f"golden-{task.id}", max_events=4000)
    policy = RuntimePolicy(
        budget=Budget(max_rounds=task.expected.max_turns),
        guards=GuardPolicy(),
    )
    messages = [
        {"role": "system", "content": "You are a deterministic eval model."},
        {"role": "user", "content": task.prompt},
    ]
    result = {}
    error = ""
    try:
        result = run_agent(
            messages,
            tool_specs(task.mode),
            replay.call_model,
            env.run_tool,
            lambda _message, _text: None,
            max_steps=policy.budget.max_rounds,
            trace=trace,
            policy=policy,
        )
    except Exception as exc:  # a failed task is data, not a crashed suite
        error = f"{type(exc).__name__}: {exc}"
        result = {"content": "", "cancelled": False}
    scores = {
        name: score.as_dict() for name, score in score_task(
            task,
            env.observation(),
            env.calls,
            trace.events,
            result,
            replay.index,
            _tokens_from_events(trace.events),
        ).items()
    }
    passed = all(score.get("passed") for score in scores.values())
    if error:
        passed = False
    return TaskRun(
        id=task.id,
        passed=passed,
        scores=scores,
        observation=env.observation(),
        result=result,
        error=error,
        turns=replay.index,
        tokens=_tokens_from_events(trace.events),
        tool_calls=[
            str(call.get("name") or "") for call in env.calls
        ],
        events=_event_summary(trace.events),
        duration_ms=int((time.perf_counter() - started) * 1000),
        held_out=task.held_out,
        version=task.version,
    )


def run_suite(tasks, suite_dir=None):
    """Run every task in order and return the per-task results."""
    return [run_task(task, suite_dir=suite_dir) for task in tasks]
