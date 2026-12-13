# -*- coding: utf-8 -*-
"""Serializable guard state, checkpoints and resume wiring."""

import json
import tempfile
import unittest
from pathlib import Path

from isoxya.ai.agent.loop import run_agent
from isoxya.ai.harness import (
    PreWriteProbeGuard, RepeatFailureGuard, SelectorProbeGuard,
    ThoughtNudgeGuard, ThoughtRequirementGuard, capture_guard_state,
    restore_guard_state,
)
from isoxya.ai.runtime.checkpoint import GuardCheckpoint, checkpoint_for
from isoxya.ai.runtime.guards import GuardEffect, GuardEffectType, GuardState
from isoxya.ai.runtime.transient import TransientExecuteGuard


def _execute_call(selector="#submit"):
    return {
        "name": "run_command",
        "arguments": {"commands": [
            f"actions\\execute\\Press_Element\\selector={selector}",
        ]},
    }


def _write_call():
    return {
        "name": "run_command",
        "arguments": {"commands": ["actions\\add\\Comment\\text=hello"]},
    }


def _ok(content="ok"):
    return {"ok": True, "content": content}


def _failed(content="No match."):
    return {"ok": False, "content": content}


def _tool(name):
    return {"type": "function", "function": {"name": name}}


class GuardStateTest(unittest.TestCase):
    def test_state_round_trips_and_clamps_counters(self):
        state = GuardState(
            repeat_signature="call\0{}",
            repeat_count=2,
            repeat_noted=True,
            selector_signature="css\0#email",
            selector_count=3,
            selector="#email",
            prewrite_active=False,
            prewrite_planned=True,
            prewrite_probes=7,
            prewrite_restricted=True,
            prewrite_plan_note_at=5,
            prewrite_probe_note_at=6,
            thought_since_write=True,
            thought_write_count=4,
            thought_note_at=2,
            transient_count=2,
            transient_signature="call",
            transient_repeats=1,
            transient_failures=1,
            transient_noted=True,
            transient_note_at=1,
            retry_counters={"model": 2},
        )
        copied = GuardState.from_dict(state.to_dict())
        self.assertEqual(copied, state)
        self.assertIsNot(copied.retry_counters, state.retry_counters)

        malformed = GuardState.from_dict({
            "repeat_count": -5,
            "prewrite_probes": "many",
            "retry_counters": {"model": -2, "tool": "3"},
        })
        self.assertEqual(malformed.repeat_count, 0)
        self.assertEqual(malformed.prewrite_probes, 0)
        self.assertEqual(malformed.transient_count, 0)
        self.assertFalse(malformed.transient_noted)
        self.assertEqual(malformed.retry_counters, {"model": 0, "tool": 3})

    def test_old_one_shot_flags_become_interval_positions(self):
        state = GuardState.from_dict({
            "prewrite_probes": 5,
            "prewrite_plan_noted": True,
            "prewrite_probe_noted": True,
            "thought_write_count": 2,
            "thought_noted": True,
            "transient_count": 4,
            "transient_noted": True,
        })
        self.assertEqual(state.prewrite_plan_note_at, 5)
        self.assertEqual(state.prewrite_probe_note_at, 5)
        self.assertEqual(state.thought_note_at, 2)
        self.assertEqual(state.transient_note_at, 4)

    def test_transient_execute_budget_resets_on_a_write(self):
        guard = TransientExecuteGuard(
            limit=2, failure_limit=5, repeat_limit=5)
        self.assertIsNone(guard.observe(_execute_call("#a"), _ok()))
        self.assertEqual(guard.observe(_execute_call("#b"), _ok()), "note")
        kept, note = guard.filter_calls([_execute_call("#c")])
        self.assertEqual(len(kept), 1)
        self.assertIsNone(note)

        kept, note = guard.filter_calls([_write_call()])
        self.assertIsNone(note)
        self.assertEqual(len(kept), 1)
        kept, note = guard.filter_calls([_execute_call("#d")])
        self.assertIsNone(note)
        self.assertEqual(len(kept), 1)

    def test_transient_execute_filter_notes_on_the_interval(self):
        guard = TransientExecuteGuard(
            limit=1, failure_limit=5, repeat_limit=5, repeat_every=3)
        guard.count = 1
        kept, note = guard.filter_calls([_execute_call("#a")])
        self.assertEqual(len(kept), 1)
        self.assertIn("budget", note)
        kept, note = guard.filter_calls([_execute_call("#b")])
        self.assertEqual(len(kept), 1)
        self.assertIsNone(note)
        guard.count = 4
        kept, note = guard.filter_calls([_execute_call("#c")])
        self.assertIn("budget", note)

    def test_transient_execute_stops_on_a_repeated_result(self):
        guard = TransientExecuteGuard(
            limit=10, failure_limit=5, repeat_limit=2)
        call = _execute_call()
        self.assertIsNone(guard.observe(call, _ok("same page")))
        self.assertEqual(guard.observe(call, _ok("same page")), "stop")

    def test_transient_execute_stops_on_consecutive_failures(self):
        guard = TransientExecuteGuard(
            limit=10, failure_limit=2, repeat_limit=10)
        self.assertIsNone(guard.observe(_execute_call("#a"), _failed()))
        self.assertEqual(guard.observe(_execute_call("#b"), _failed()), "stop")

    def test_effect_constructors_are_typed(self):
        call = {"name": "run_command"}
        self.assertTrue(GuardEffect.drop(call, "no thought").dropped)
        self.assertFalse(GuardEffect.annotate(call, "note").dropped)
        self.assertTrue(GuardEffect.stop("done").stopped)
        self.assertIs(
            GuardEffect.none().kind, GuardEffectType.NONE)
        self.assertEqual(
            GuardEffect.stop("done", {"reason": "x"}).receipt,
            {"reason": "x"})

    def test_each_guard_restores_its_own_counters(self):
        failure = {"ok": False, "content": "No match."}
        call = {
            "name": "browser_read",
            "arguments": {
                "op": "dom", "selector": "#email", "selector_type": "css",
            },
        }
        repeat = RepeatFailureGuard(note_after=2, stop_after=3)
        repeat.observe(call, failure)
        repeat.observe(call, failure)
        selectors = SelectorProbeGuard(3)
        selectors.observe(call, failure)
        selectors.observe(call, failure)
        prewrite = PreWriteProbeGuard(enabled=True, limit=2)
        prewrite.planned = True
        prewrite.probes = 2
        prewrite.restricted = True
        prewrite.plan_note_at = 1
        prewrite.probe_note_at = 2
        thoughts = ThoughtNudgeGuard(3)
        thoughts.count = 2
        thought_required = ThoughtRequirementGuard()
        thought_required.thought_since_write = True
        thought_required.write_count = 3
        thought_required.note_at = 2
        transient = TransientExecuteGuard(
            limit=5, failure_limit=5, repeat_limit=5)
        transient.observe(_execute_call(), _ok())

        state = capture_guard_state(
            failures=repeat, selectors=selectors, prewrite=prewrite,
            thoughts=thoughts, thought_required=thought_required,
            transient=transient)
        self.assertEqual(state.repeat_count, 2)
        self.assertTrue(state.repeat_noted)
        self.assertEqual(state.selector_count, 2)
        self.assertEqual(state.prewrite_probes, 2)
        self.assertTrue(state.prewrite_restricted)
        self.assertEqual(state.prewrite_plan_note_at, 1)
        self.assertEqual(state.prewrite_probe_note_at, 2)
        self.assertEqual(state.thought_count, 2)
        self.assertTrue(state.thought_since_write)
        self.assertEqual(state.thought_write_count, 3)
        self.assertEqual(state.thought_note_at, 2)
        self.assertEqual(state.transient_count, 1)

        restored_repeat = RepeatFailureGuard(note_after=2, stop_after=3)
        restored_selectors = SelectorProbeGuard(3)
        restored_prewrite = PreWriteProbeGuard(enabled=True, limit=5)
        restored_thoughts = ThoughtNudgeGuard(3)
        restored_required = ThoughtRequirementGuard()
        restored_transient = TransientExecuteGuard(
            limit=5, failure_limit=5, repeat_limit=5)
        restore_guard_state(
            state, failures=restored_repeat,
            selectors=restored_selectors, prewrite=restored_prewrite,
            thoughts=restored_thoughts,
            thought_required=restored_required, transient=restored_transient)
        self.assertEqual(
            restored_repeat.observe(call, failure), "stop")
        self.assertEqual(restored_selectors.observe(call, failure)[
            "selector"], "#email")
        self.assertTrue(restored_prewrite.restricted)
        self.assertEqual(restored_prewrite.plan_note_at, 1)
        self.assertEqual(restored_prewrite.probe_note_at, 2)
        self.assertEqual(restored_thoughts.count, 2)
        self.assertTrue(restored_required.thought_since_write)
        self.assertEqual(restored_required.write_count, 3)
        self.assertEqual(restored_required.note_at, 2)
        self.assertEqual(restored_transient.count, 1)


class GuardCheckpointTest(unittest.TestCase):
    def test_checkpoint_round_trips_and_saves_atomically(self):
        state = GuardState(
            repeat_signature="call", repeat_count=2,
            prewrite_probes=4, thought_since_write=True)
        checkpoint = checkpoint_for(state, "run-1", saved_at=123.0)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "guard.json"
            checkpoint.save(path)
            loaded = GuardCheckpoint.load(path)
            self.assertEqual(loaded.run_id, "run-1")
            self.assertEqual(loaded.saved_at, 123.0)
            self.assertEqual(loaded.state, state)
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["run_id"], "run-1")
            self.assertEqual(payload["state"]["prewrite_probes"], 4)

    def test_malformed_checkpoint_is_empty_and_load_failure_is_none(self):
        loaded = GuardCheckpoint.loads("{not json")
        self.assertEqual(loaded.state, GuardState())
        self.assertIsNone(GuardCheckpoint.load("/does/not/exist"))


class GuardResumeTest(unittest.TestCase):
    def test_resume_keeps_the_probe_note_without_hiding_tools(self):
        names = (
            "run_command", "update_plan", "ask_user", "thought",
            "project", "help", "browser_read",
        )
        offered = []
        state = GuardState(
            prewrite_planned=True,
            prewrite_probes=6,
            prewrite_restricted=True,
        )

        def call_model(messages, tools, on_chunk, should_stop):
            offered.append([
                spec["function"]["name"] for spec in tools
            ])
            return {"content": "done", "tool_calls": []}

        result = run_agent(
            [], [_tool(name) for name in names], call_model,
            lambda call: {"ok": True, "content": "ok"},
            lambda _message, _text: None, max_steps=2,
            guard_state=state,
        )
        self.assertEqual(result["content"], "done")
        self.assertEqual(offered[0], list(names))
        self.assertTrue(result["guard_state"].prewrite_planned)
        self.assertTrue(result["guard_state"].prewrite_restricted)

    def test_resume_keeps_the_thought_gate_open(self):
        names = ("run_command", "update_plan", "thought")
        turns = [
            {"content": "", "tool_calls": [
                {"id": "w1", "name": "run_command",
                 "arguments": {"commands": ["actions\\add\\Open_URL"]}},
            ]},
            {"content": "done", "tool_calls": []},
        ]
        index = {"value": 0}
        run_calls = []

        def call_model(messages, tools, on_chunk, should_stop):
            turn = turns[min(index["value"], len(turns) - 1)]
            index["value"] += 1
            return json.loads(json.dumps(turn))

        def run_tool(call):
            run_calls.append(call.get("name"))
            return {"ok": True, "content": "ok"}

        state = GuardState(
            prewrite_active=False, thought_since_write=True)
        result = run_agent(
            [], [_tool(name) for name in names], call_model, run_tool,
            lambda _message, _text: None, max_steps=2,
            guard_state=state,
        )
        self.assertEqual(result["content"], "done")
        self.assertEqual(run_calls, ["run_command"])
        self.assertFalse(result["guard_state"].thought_since_write)

    def test_guard_progress_is_published_and_traced(self):
        names = ("run_command", "update_plan", "ask_user", "thought")
        turns = [
            {"content": "", "tool_calls": [
                {"id": "p1", "name": "update_plan", "arguments": {
                    "goal": "Build one action",
                    "steps": [{"text": "Build it", "status": "in_progress"}],
                }},
            ]},
            {"content": "done", "tool_calls": []},
        ]
        index = {"value": 0}
        snapshots = []

        def call_model(messages, tools, on_chunk, should_stop):
            turn = turns[min(index["value"], len(turns) - 1)]
            index["value"] += 1
            return json.loads(json.dumps(turn))

        class Trace:
            def __init__(self):
                self.events = []

            def add(self, kind, **data):
                self.events.append({"kind": kind, **data})

        trace = Trace()
        result = run_agent(
            [], [_tool(name) for name in names], call_model,
            lambda call: {"ok": True, "content": "ok"},
            lambda _message, _text: None, max_steps=2, trace=trace,
            on_guard_state=snapshots.append,
        )
        self.assertEqual(result["content"], "done")
        self.assertTrue(any(
            snapshot.prewrite_planned for snapshot in snapshots))
        self.assertTrue(any(
            event.get("kind") == "run_end"
            and event.get("guard_state", {}).get("prewrite_planned")
            for event in trace.events))


if __name__ == "__main__":
    unittest.main()
