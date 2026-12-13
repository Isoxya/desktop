# -*- coding: utf-8 -*-
"""Headless harness checks: traces, guards, plan, compaction and replays."""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from isoxya.ai.agent.default_prompts import (
    DEFAULT_AGENT_PROMPT, DEFAULT_BUILD_PROMPT,
)
from isoxya.ai.agent.loop import run_agent
from isoxya.ai.agent.prompts import MID_RUN_USER_PREFIX, build_system_prompt
from isoxya.ai.agent.tools.actions import _action_catalog
from isoxya.ai.agent.tools.common import (
    AGENT_COMMAND_IDS, ToolError, _public_command_id,
)
from isoxya.ai.agent.tools.reads import _execute_help, _render_help
from isoxya.ai.agent.tools.registry import execute_tool, prepare_tool
from isoxya.ai.agent.tools.specs import tool_specs
from isoxya.ai.client import build_agent_messages
from isoxya.ai.context import (
    SUMMARY_SYSTEM_PROMPT, summary_message, transcript_for_summary,
)
from isoxya.ai.harness import (
    NO_PROGRESS_NOTE, PLAN_FIRST_NOTE, PRE_WRITE_PROBE_NOTE,
    REPEATED_FAILURE_STOP, REPEATED_READ_NOTE, THOUGHT_NUDGE_NOTE,
    THOUGHT_REQUIRED_NOTE,
    HarnessTrace, PreWriteProbeGuard, RepeatedSuccessHint,
    SelectorProbeGuard, ThoughtNudgeGuard, ThoughtRequirementGuard,
    classify_tool_result, selector_probe_signature,
)
from isoxya.ai.runtime.reads import RepeatedReadResultGuard
from isoxya.ai.runtime.config import RetryPolicy, RuntimePolicy

FIXTURES = Path(__file__).parent / "fixtures" / "harness"


def _fixture(name):
    with (FIXTURES / name).open(encoding="utf-8") as handle:
        return json.load(handle)


def _thought_texts(messages):
    """The text of every thought call the model or a guard produced."""
    texts = []
    for message in messages:
        if message.get("role") != "assistant":
            continue
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            if function.get("name") != "thought":
                continue
            arguments = function.get("arguments") or {}
            if isinstance(arguments, dict):
                texts.append(str(arguments.get("text") or ""))
    return texts


def _window(**overrides):
    values = {
        "actions": [],
        "variables": {},
        "subflows": [],
        "ai_config": {},
        "is_running": False,
        "project_locked": False,
        "state_file_path": "",
        "editor_context": "project",
        "active_subflow_id": "",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _replay(name):
    fixture = _fixture(name)
    messages = []
    calls = []
    requests = []
    on_tool_calls = []
    turn = {"index": 0}

    def call_model(provider_messages, tools, on_chunk, should_stop):
        requests.append({
            "tools": list(tools),
            "messages": [
                dict(message) for message in provider_messages
            ],
        })
        turns = fixture["model_turns"]
        current = turns[min(turn["index"], len(turns) - 1)]
        turn["index"] += 1
        return json.loads(json.dumps(current))

    def run_tool(call):
        calls.append(call)
        if call.get("name") == "ask_user":
            return {"ok": True, "content": fixture.get("ask_answer", "ok")}
        result = fixture.get("tool_results", {}).get(call.get("name"))
        if result is None:
            return {"ok": True, "content": "ok"}
        return json.loads(json.dumps(result))

    def save_calls(batch):
        on_tool_calls.append(batch)

    trace = HarnessTrace("fixture-" + name)
    result = run_agent(
        messages,
        [{"type": "function", "function": {"name": "thought"}}],
        call_model,
        run_tool,
        lambda _message, _text: None,
        max_steps=fixture.get("max_steps"),
        on_tool_calls=save_calls,
        trace=trace,
    )
    return fixture, result, messages, calls, requests, on_tool_calls, trace


class HarnessTraceTest(unittest.TestCase):
    def test_trace_redacts_secret_named_fields(self):
        trace = HarnessTrace("redaction")
        trace.add(
            "tool_result",
            api_key="hunter2",
            note="plain",
            nested={"password": "swordfish"},
        )
        event = trace.events[0]
        self.assertEqual(event["api_key"], "***")
        self.assertEqual(event["nested"]["password"], "***")
        self.assertEqual(event["note"], "plain")
        self.assertNotIn("hunter2", trace.as_json())
        self.assertNotIn("swordfish", trace.as_json())

    def test_failure_taxonomy_is_stable_for_known_errors(self):
        self.assertEqual(classify_tool_result(
            {"ok": False, "content": "There is no action with the id \"x\"."},
        ), "wrong_action_or_tool")
        self.assertEqual(classify_tool_result(
            {"ok": False, "content": "The selector is required."},
        ), "invalid_call")
        self.assertEqual(classify_tool_result(
            {"ok": False, "content": (
                "The command could not be prepared.\n"
                "Command: actions\\add\n"
                "Why: required arguments are missing or invalid")},
        ), "invalid_call")
        self.assertEqual(classify_tool_result(
            {"ok": True, "content": "done"},
        ), "ok")

    def test_selector_signature_names_the_exact_probe(self):
        call = {
            "name": "browser_read",
            "arguments": {
                "op": "dom", "selector": "#email",
                "selector_type": "CSS",
            },
        }
        self.assertEqual(selector_probe_signature(call), "css\0#email")
        self.assertIsNone(selector_probe_signature({
            "name": "browser_read", "arguments": {"op": "url"},
        }))
        guard = SelectorProbeGuard()
        failure = {"ok": False, "content": "No match."}
        self.assertIsNone(guard.observe(call, failure))
        self.assertIsNone(guard.observe(call, failure))
        help_info = guard.observe(call, failure)
        self.assertEqual(help_info["selector"], "#email")
        self.assertIn("three", help_info["question"])


class RepeatedSuccessHintTest(unittest.TestCase):
    def test_the_second_identical_success_gets_one_note(self):
        hint = RepeatedSuccessHint()
        call = {
            "name": "project",
            "arguments": {"op": "search", "query": "Sleep"},
        }
        result = {"ok": True, "content": "No saved project entries match"}
        self.assertIsNone(hint.observe(call, result))
        self.assertEqual(hint.observe(call, result), NO_PROGRESS_NOTE)
        self.assertIsNone(hint.observe(call, result))

    def test_a_changed_result_resets_the_noop_counter(self):
        hint = RepeatedSuccessHint()
        call = {"name": "help", "arguments": {"query": "click"}}
        self.assertIsNone(hint.observe(
            call, {"ok": True, "content": "first"}))
        self.assertIsNone(hint.observe(
            call, {"ok": True, "content": "second"}))
        self.assertEqual(hint.observe(
            call, {"ok": True, "content": "second"}), NO_PROGRESS_NOTE)
        self.assertIsNone(hint.observe(
            call, {"ok": True, "content": "second"}))

    def test_writes_and_failures_are_not_noop_hinted(self):
        hint = RepeatedSuccessHint()
        write = {"name": "run_command", "arguments": {"commands": ["x"]}}
        result = {"ok": True, "content": "done"}
        for _ in range(4):
            self.assertIsNone(hint.observe(write, result))
        read = {"name": "help", "arguments": {"query": "click"}}
        failed = {"ok": False, "content": "no"}
        self.assertIsNone(hint.observe(read, failed))
        self.assertIsNone(hint.observe(read, failed))


class RepeatedReadResultGuardTest(unittest.TestCase):
    def test_changed_selectors_with_the_same_result_nudge_then_ask(self):
        guard = RepeatedReadResultGuard()
        result = {"ok": True, "content": "DOM matches the same bubble"}
        for index in range(2):
            self.assertIsNone(guard.observe({
                "name": "browser_read",
                "arguments": {"selector": f"div:nth-child({index})"},
            }, result))
        self.assertEqual(guard.observe({
            "name": "browser_read",
            "arguments": {"selector": "div:nth-child(3)"},
        }, result), "note")
        self.assertEqual(guard.observe({
            "name": "browser_read",
            "arguments": {"selector": "div:nth-child(4)"},
        }, result), "ask")

    def test_a_thought_does_not_reset_the_count(self):
        guard = RepeatedReadResultGuard()
        result = {"ok": True, "content": "same"}
        self.assertIsNone(guard.observe({
            "name": "browser_read", "arguments": {"selector": "a"},
        }, result))
        self.assertIsNone(guard.observe({
            "name": "thought", "arguments": {"text": "I will probe again."},
        }, {"ok": True, "content": "Noted."}))
        self.assertIsNone(guard.observe({
            "name": "browser_read", "arguments": {"selector": "b"},
        }, result))
        self.assertEqual(guard.observe({
            "name": "browser_read", "arguments": {"selector": "c"},
        }, result), "note")

    def test_an_interleaved_read_tool_does_not_reset_the_count(self):
        guard = RepeatedReadResultGuard()
        same = {"ok": True, "content": "same"}
        self.assertIsNone(guard.observe({
            "name": "browser_read", "arguments": {"selector": "a"},
        }, same))
        self.assertIsNone(guard.observe({
            "name": "help", "arguments": {"query": "click"},
        }, {"ok": True, "content": "Action catalog: click"}))
        self.assertIsNone(guard.observe({
            "name": "browser_read", "arguments": {"selector": "b"},
        }, same))
        self.assertEqual(guard.observe({
            "name": "browser_read", "arguments": {"selector": "c"},
        }, same), "note")

    def test_an_answer_and_a_changed_result_reset_the_count(self):
        guard = RepeatedReadResultGuard()
        same = {"ok": True, "content": "same"}
        self.assertIsNone(guard.observe({
            "name": "browser_read", "arguments": {"selector": "a"},
        }, same))
        self.assertIsNone(guard.observe({
            "name": "ask_user", "arguments": {"question": "Where?"},
        }, {"ok": True, "content": "Use the second bubble."}))
        self.assertIsNone(guard.observe({
            "name": "browser_read", "arguments": {"selector": "b"},
        }, same))
        self.assertIsNone(guard.observe({
            "name": "browser_read", "arguments": {"selector": "c"},
        }, {"ok": True, "content": "different"}))

    def test_writes_and_failures_reset_the_count(self):
        guard = RepeatedReadResultGuard()
        same = {"ok": True, "content": "same"}
        self.assertIsNone(guard.observe({
            "name": "browser_read", "arguments": {"selector": "a"},
        }, same))
        self.assertIsNone(guard.observe({
            "name": "run_command", "arguments": {"commands": ["x"]},
        }, {"ok": True, "content": "done"}))
        self.assertIsNone(guard.observe({
            "name": "browser_read", "arguments": {"selector": "b"},
        }, same))
        self.assertIsNone(guard.observe({
            "name": "browser_read", "arguments": {"selector": "c"},
        }, {"ok": False, "content": "no"}))


class NoProgressLoopTest(unittest.TestCase):
    def test_a_repeated_successful_read_becomes_a_self_thought(self):
        turns = [
            {"content": "", "tool_calls": [{
                "id": "c1", "name": "help",
                "arguments": {"query": "click"},
            }]},
            {"content": "", "tool_calls": [{
                "id": "c2", "name": "help",
                "arguments": {"query": "click"},
            }]},
            {"content": "done", "tool_calls": []},
        ]
        requests = []

        def call_model(messages, tools, on_chunk, should_stop):
            requests.append([
                dict(message) for message in messages
            ])
            return turns.pop(0)

        run_agent(
            [], [
                {"type": "function", "function": {"name": "help"}},
                {"type": "function", "function": {"name": "thought"}},
            ],
            call_model,
            lambda _call: {"ok": True, "content": "Action catalog: click"},
            lambda _message, _text: None,
            max_steps=3,
        )
        self.assertIn(NO_PROGRESS_NOTE, _thought_texts(requests[-1]))

    def test_a_tool_set_without_thought_gets_a_user_nudge(self):
        turns = [
            {"content": "", "tool_calls": [{
                "id": "c1", "name": "help",
                "arguments": {"query": "click"},
            }]},
            {"content": "", "tool_calls": [{
                "id": "c2", "name": "help",
                "arguments": {"query": "click"},
            }]},
            {"content": "done", "tool_calls": []},
        ]
        requests = []

        def call_model(messages, tools, on_chunk, should_stop):
            requests.append([
                dict(message) for message in messages
            ])
            return turns.pop(0)

        run_agent(
            [], [{"type": "function", "function": {"name": "help"}}],
            call_model,
            lambda _call: {"ok": True, "content": "Action catalog: click"},
            lambda _message, _text: None,
            max_steps=3,
        )
        self.assertTrue(any(
            message.get("role") == "user"
            and NO_PROGRESS_NOTE in message.get("content", "")
            for message in requests[-1]))


class RepeatedReadLoopTest(unittest.TestCase):
    def test_repeated_unchanged_reads_ask_the_user_for_help(self):
        turns = [
            {"content": "", "tool_calls": [{
                "id": f"r{index}", "name": "browser_read",
                "arguments": {
                    "op": "dom", "selector": f"div:nth-child({index})",
                },
            }]} for index in range(1, 5)
        ] + [{"content": "done", "tool_calls": []}]
        requests = []
        asked = []

        def call_model(messages, tools, on_chunk, should_stop):
            requests.append([
                dict(message) for message in messages
            ])
            return turns.pop(0)

        def run_tool(call):
            if call.get("name") == "ask_user":
                asked.append(call.get("arguments", {}).get("question", ""))
                return {"ok": True, "content": "Use the second bubble."}
            if call.get("name") == "thought":
                return {"ok": True, "content": "Noted."}
            return {"ok": True, "content": "DOM matches the same bubble"}

        result = run_agent(
            [], [
                {"type": "function", "function": {"name": "browser_read"}},
                {"type": "function", "function": {"name": "thought"}},
                {"type": "function", "function": {"name": "ask_user"}},
            ],
            call_model,
            run_tool,
            lambda _message, _text: None,
            max_steps=6,
        )
        self.assertEqual(result["content"], "done")
        self.assertEqual(len(asked), 1)
        self.assertIn("same result", asked[0])
        self.assertIn(REPEATED_READ_NOTE, _thought_texts(requests[-1]))


class PreWriteProbeTest(unittest.TestCase):
    def test_the_build_guard_notes_after_the_read_budget(self):
        guard = PreWriteProbeGuard(enabled=True, limit=2)
        read = {"name": "project", "arguments": {"op": "overview"}}
        self.assertIsNone(guard.observe(read))
        self.assertIsNone(guard.observe(read))
        self.assertEqual(guard.observe(read), PRE_WRITE_PROBE_NOTE)
        self.assertIsNone(guard.observe({
            "name": "run_command", "arguments": {"commands": []},
        }))
        self.assertIsNone(guard.observe(read))

    def test_the_plan_note_repeats_after_the_interval(self):
        guard = PreWriteProbeGuard(
            enabled=True, limit=5, repeat_every=2)
        read = {"name": "browser_read", "arguments": {"op": "dom"}}
        _, note = guard.filter_calls([read])
        self.assertEqual(note, PLAN_FIRST_NOTE)
        guard.observe(read)
        _, note = guard.filter_calls([read])
        self.assertIsNone(note)
        guard.observe(read)
        _, note = guard.filter_calls([read])
        self.assertEqual(note, PLAN_FIRST_NOTE)

    def test_the_probe_note_repeats_after_the_interval(self):
        guard = PreWriteProbeGuard(
            enabled=True, limit=1, repeat_every=2)
        guard.planned = True
        read = {"name": "browser_read", "arguments": {"op": "dom"}}

        def run_batch():
            _, note = guard.filter_calls([read])
            return note or guard.observe(read)

        self.assertIsNone(run_batch())
        self.assertEqual(run_batch(), PRE_WRITE_PROBE_NOTE)
        self.assertIsNone(run_batch())
        self.assertEqual(run_batch(), PRE_WRITE_PROBE_NOTE)

    def test_the_build_guard_does_not_apply_without_run_command(self):
        guard = PreWriteProbeGuard(enabled=False)
        read = {"name": "browser_read", "arguments": {"op": "dom"}}
        for _ in range(20):
            self.assertIsNone(guard.observe(read))

    def test_non_read_tools_do_not_spend_the_probe_budget(self):
        guard = PreWriteProbeGuard(enabled=True, limit=1)
        self.assertIsNone(guard.observe({
            "name": "update_plan", "arguments": {},
        }))
        self.assertIsNone(guard.observe({
            "name": "thought", "arguments": {},
        }))
        self.assertIsNone(guard.observe({
            "name": "browser_read",
            "arguments": {"op": "dom", "selector": "#email"},
        }))
        self.assertEqual(guard.observe({
            "name": "browser_read",
            "arguments": {"op": "dom", "selector": "#name"},
        }), PRE_WRITE_PROBE_NOTE)

    def test_run_agent_keeps_tools_available_and_only_notes_guidance(self):
        names = (
            "run_command", "update_plan", "ask_user", "thought",
            "project", "inspect", "help", "browser_read", "run_log",
        )
        tools = [
            {"type": "function", "function": {"name": name}}
            for name in names
        ]
        turns = [
            {"content": "", "tool_calls": [
                {"id": "p1", "name": "project",
                 "arguments": {"op": "overview"}},
                {"id": "p2", "name": "browser_read",
                 "arguments": {"op": "dom", "selector": "#email"}},
                {"id": "p3", "name": "update_plan", "arguments": {
                    "goal": "open the login page",
                    "steps": [{"text": "open the page",
                               "status": "in_progress"}],
                    "next_step": "open the page",
                }},
            ]},
            {"content": "", "tool_calls": [
                {"id": "r1", "name": "browser_read",
                 "arguments": {"op": "dom", "selector": "#email"}},
                {"id": "r2", "name": "browser_read",
                 "arguments": {"op": "url"}},
                {"id": "r3", "name": "browser_read",
                 "arguments": {"op": "text"}},
                {"id": "r4", "name": "project",
                 "arguments": {"op": "search", "query": "login"}},
                {"id": "r5", "name": "inspect",
                 "arguments": {"kind": "variable", "path": "email"}},
                {"id": "r6", "name": "browser_read",
                 "arguments": {"op": "dom", "selector": "#name"}},
            ]},
            {"content": "", "tool_calls": [
                {"id": "c1", "name": "help",
                 "arguments": {"id": "actions\\add",
                               "action": "Open_URL"}},
                {"id": "c2", "name": "help",
                 "arguments": {"id": "actions\\add",
                               "action": "Type_Text"}},
            ]},
            {"content": "", "tool_calls": [
                {"id": "t1", "name": "thought",
                 "arguments": {"text": "Build the Open_URL action now."}},
                {"id": "w1", "name": "run_command",
                 "arguments": {"commands": ["actions\\add\\Open_URL"]}},
            ]},
            {"content": "done", "tool_calls": []},
        ]
        requests = []
        run_calls = []
        index = {"value": 0}

        def call_model(messages, offered, on_chunk, should_stop):
            requests.append([
                spec["function"]["name"] for spec in offered
            ])
            turn = turns[min(index["value"], len(turns) - 1)]
            index["value"] += 1
            return json.loads(json.dumps(turn))

        def run_tool(call):
            run_calls.append(call.get("name"))
            return {"ok": True, "content": str(call.get("id") or "ok")}

        messages = []
        result = run_agent(
            messages, tools, call_model, run_tool,
            lambda _message, _text: None, max_steps=6,
        )
        self.assertEqual(result["content"], "done")
        for offered in requests:
            self.assertEqual(offered, list(names))
        self.assertEqual(run_calls.count("help"), 2)
        self.assertIn("run_command", run_calls)
        self.assertIn("browser_read", run_calls)
        self.assertIn("project", run_calls)
        thoughts = _thought_texts(messages)
        self.assertTrue(any(
            "I saved the plan" in text for text in thoughts))
        self.assertTrue(any(
            "I have used enough probes" in text for text in thoughts))
        self.assertFalse(any(
            "Only one action schema" in message.get("content", "")
            for message in messages))

    def test_a_recovery_note_repeats_only_after_the_interval(self):
        names = ("run_command", "update_plan", "thought", "help", "project")
        tools = [
            {"type": "function", "function": {"name": name}}
            for name in names
        ]
        turns = [
            {"content": "", "tool_calls": [
                {"id": "plan", "name": "update_plan", "arguments": {
                    "goal": "build the login flow",
                    "steps": [{"text": "build it",
                               "status": "in_progress"}],
                }},
            ]},
            {"content": "", "tool_calls": [
                {"id": f"r{index}", "name": "project",
                 "arguments": {"op": "overview"}}
                for index in range(6)
            ]},
            {"content": "", "tool_calls": [
                {"id": "h1", "name": "help", "arguments": {}},
                {"id": "h2", "name": "help", "arguments": {}},
            ]},
            {"content": "", "tool_calls": [
                {"id": f"h{index}", "name": "help", "arguments": {}}
                for index in range(3, 11)
            ]},
            {"content": "done", "tool_calls": []},
        ]
        index = {"value": 0}

        def call_model(messages, offered, on_chunk, should_stop):
            turn = turns[min(index["value"], len(turns) - 1)]
            index["value"] += 1
            return json.loads(json.dumps(turn))

        def run_tool(call):
            return {"ok": True, "content": str(call.get("id") or "ok")}

        messages = []
        result = run_agent(
            messages, tools, call_model, run_tool,
            lambda _message, _text: None, max_steps=8,
        )
        self.assertEqual(result["content"], "done")
        # Sixteen reads cross the probe budget.  The note appears at the limit
        # and once more after the ten-read cooldown, not on every help call.
        self.assertEqual(
            sum("I have used enough probes" in text
                for text in _thought_texts(messages)),
            2,
        )

    def test_an_answer_to_ask_user_is_not_followed_by_a_nudge(self):
        names = ("run_command", "update_plan", "thought", "help", "ask_user")
        tools = [
            {"type": "function", "function": {"name": name}}
            for name in names
        ]
        turns = [
            {"content": "", "tool_calls": [
                {"id": "q1", "name": "ask_user", "arguments": {
                    "question": "Which selector should I use?",
                }},
                {"id": "h1", "name": "help", "arguments": {}},
            ]},
            {"content": "", "tool_calls": [
                {"id": "h2", "name": "help", "arguments": {}},
            ]},
            {"content": "done", "tool_calls": []},
        ]
        index = {"value": 0}

        def call_model(messages, offered, on_chunk, should_stop):
            turn = turns[min(index["value"], len(turns) - 1)]
            index["value"] += 1
            return json.loads(json.dumps(turn))

        def run_tool(call):
            if call.get("name") == "ask_user":
                return {"ok": True, "content": "#bubble"}
            return {"ok": True, "content": "ok"}

        messages = []
        result = run_agent(
            messages, tools, call_model, run_tool,
            lambda _message, _text: None, max_steps=5,
        )
        self.assertEqual(result["content"], "done")
        self.assertEqual(_thought_texts(messages), [])
        self.assertTrue(any(
            message.get("role") == "tool"
            and message.get("content") == "#bubble"
            for message in messages))


class ThoughtRequirementTest(unittest.TestCase):
    def _calls(self, *names):
        return [
            {"id": str(index), "name": name, "arguments": {}}
            for index, name in enumerate(names)
        ]

    def test_a_write_without_a_thought_is_kept_with_a_note(self):
        guard = ThoughtRequirementGuard()
        calls = self._calls("run_command")
        kept, note = guard.filter_calls(calls)
        self.assertEqual(kept, calls)
        self.assertEqual(note, THOUGHT_REQUIRED_NOTE)

    def test_a_thought_before_a_write_clears_the_note_for_that_write(self):
        guard = ThoughtRequirementGuard()
        calls = self._calls("thought", "run_command")
        kept, note = guard.filter_calls(calls)
        self.assertEqual(kept, calls)
        self.assertIsNone(note)
        for call in kept:
            guard.observe(call)
        kept, note = guard.filter_calls(self._calls("run_command"))
        self.assertEqual(len(kept), 1)
        self.assertEqual(note, THOUGHT_REQUIRED_NOTE)

    def test_a_thought_after_a_write_unlocks_the_next_write(self):
        guard = ThoughtRequirementGuard()
        calls = self._calls("run_command", "thought")
        kept, note = guard.filter_calls(calls)
        self.assertEqual([call["name"] for call in kept],
                         ["run_command", "thought"])
        self.assertEqual(note, THOUGHT_REQUIRED_NOTE)
        kept, note = guard.filter_calls(self._calls("run_command"))
        self.assertEqual([call["name"] for call in kept], ["run_command"])
        self.assertIsNone(note)

    def test_a_second_thoughtless_write_does_not_repeat_the_note(self):
        guard = ThoughtRequirementGuard()
        write = self._calls("run_command")
        _, note = guard.filter_calls(write)
        self.assertEqual(note, THOUGHT_REQUIRED_NOTE)
        guard.observe(write[0])
        _, note = guard.filter_calls(self._calls("run_command"))
        self.assertIsNone(note)
        guard.observe(
            {"name": "thought"}, {"ok": True, "content": "Noted."})
        guard.observe(write[0])
        _, note = guard.filter_calls(self._calls("run_command"))
        self.assertEqual(note, THOUGHT_REQUIRED_NOTE)

    def test_a_thoughtless_write_repeats_after_the_interval(self):
        guard = ThoughtRequirementGuard(repeat_every=2)
        write = self._calls("run_command")
        _, note = guard.filter_calls(write)
        self.assertEqual(note, THOUGHT_REQUIRED_NOTE)
        guard.observe(write[0])
        _, note = guard.filter_calls(write)
        self.assertIsNone(note)
        guard.observe(write[0])
        _, note = guard.filter_calls(write)
        self.assertEqual(note, THOUGHT_REQUIRED_NOTE)

    def test_the_default_write_thought_interval_is_ten(self):
        guard = ThoughtRequirementGuard()
        write = self._calls("run_command")
        _, note = guard.filter_calls(write)
        self.assertEqual(note, THOUGHT_REQUIRED_NOTE)
        for _index in range(9):
            guard.observe(write[0])
            _, note = guard.filter_calls(write)
            self.assertIsNone(note)
        guard.observe(write[0])
        _, note = guard.filter_calls(write)
        self.assertEqual(note, THOUGHT_REQUIRED_NOTE)

    def test_reads_do_not_need_a_thought(self):
        guard = ThoughtRequirementGuard()
        calls = self._calls("browser_read", "inspect")
        kept, note = guard.filter_calls(calls)
        self.assertEqual(kept, calls)
        self.assertIsNone(note)

    def test_a_failed_thought_keeps_the_write_and_notes_it(self):
        guard = ThoughtRequirementGuard()
        guard.observe(
            {"name": "thought"},
            {"ok": False, "content": "The thought text is required."},
        )
        calls = self._calls("run_command")
        kept, note = guard.filter_calls(calls)
        self.assertEqual(kept, calls)
        self.assertEqual(note, THOUGHT_REQUIRED_NOTE)

    def test_run_agent_notes_a_write_without_a_thought(self):
        names = ("run_command", "update_plan", "thought")
        tools = [
            {"type": "function", "function": {"name": name}}
            for name in names
        ]
        turns = [
            {"content": "", "tool_calls": [
                {"id": "p1", "name": "update_plan", "arguments": {
                    "goal": "Build one action",
                    "steps": [{"text": "Build it", "status": "in_progress"}],
                }},
            ]},
            {"content": "", "tool_calls": [
                {"id": "w1", "name": "run_command",
                 "arguments": {"commands": ["actions\\add\\Open_URL"]}},
            ]},
            {"content": "", "tool_calls": [
                {"id": "t1", "name": "thought",
                 "arguments": {"text": "Build it now."}},
                {"id": "w2", "name": "run_command",
                 "arguments": {"commands": ["actions\\add\\Open_URL"]}},
            ]},
            {"content": "done", "tool_calls": []},
        ]
        index = {"value": 0}
        run_calls = []

        def call_model(messages, offered, on_chunk, should_stop):
            turn = turns[min(index["value"], len(turns) - 1)]
            index["value"] += 1
            return json.loads(json.dumps(turn))

        def run_tool(call):
            run_calls.append(call.get("name"))
            return {"ok": True, "content": "ok"}

        messages = []
        result = run_agent(
            messages, tools, call_model, run_tool,
            lambda _message, _text: None, max_steps=4,
        )
        self.assertEqual(result["content"], "done")
        self.assertEqual(
            run_calls,
            ["update_plan", "run_command", "thought", "thought",
             "run_command"])
        self.assertIn(THOUGHT_REQUIRED_NOTE, _thought_texts(messages))

    def test_a_failed_thought_in_the_same_batch_notes_the_write(self):
        tools = [
            {"type": "function", "function": {"name": name}}
            for name in ("run_command", "update_plan", "thought")
        ]
        turns = [
            {"content": "", "tool_calls": [
                {"id": "p1", "name": "update_plan", "arguments": {
                    "goal": "Build one action",
                    "steps": [{"text": "Build it", "status": "in_progress"}],
                }},
            ]},
            {"content": "", "tool_calls": [
                {"id": "t1", "name": "thought", "arguments": {}},
                {"id": "w1", "name": "run_command",
                 "arguments": {"commands": ["actions\\add\\Open_URL"]}},
            ]},
            {"content": "", "tool_calls": [
                {"id": "t2", "name": "thought",
                 "arguments": {"text": "Build it now."}},
                {"id": "w2", "name": "run_command",
                 "arguments": {"commands": ["actions\\add\\Open_URL"]}},
            ]},
            {"content": "done", "tool_calls": []},
        ]
        index = {"value": 0}
        run_calls = []

        def call_model(messages, offered, on_chunk, should_stop):
            turn = turns[min(index["value"], len(turns) - 1)]
            index["value"] += 1
            return json.loads(json.dumps(turn))

        def run_tool(call):
            if call.get("id") == "t1":
                return {
                    "ok": False,
                    "content": "The thought text is required.",
                }
            run_calls.append(call.get("name"))
            return {"ok": True, "content": "ok"}

        messages = []
        result = run_agent(
            messages, tools, call_model, run_tool,
            lambda _message, _text: None, max_steps=4,
        )
        self.assertEqual(result["content"], "done")
        self.assertEqual(
            run_calls,
            ["update_plan", "run_command", "thought", "thought",
             "run_command"])
        self.assertFalse(any(
            message.get("role") == "tool"
            and message.get("content") == (
                "The write was denied before it ran.")
            for message in messages))
        self.assertIn(THOUGHT_REQUIRED_NOTE, _thought_texts(messages))


class ToolRetryTest(unittest.TestCase):
    def _run(self, name, result, retry):
        tools = [{"type": "function", "function": {"name": name}}]
        turns = [
            {"content": "", "tool_calls": [
                {"id": "c1", "name": name, "arguments": {}},
            ]},
            {"content": "done", "tool_calls": []},
        ]
        index = {"value": 0}
        calls = []

        def call_model(messages, offered, on_chunk, should_stop):
            turn = turns[min(index["value"], len(turns) - 1)]
            index["value"] += 1
            return json.loads(json.dumps(turn))

        def run_tool(call):
            calls.append(call)
            return result(len(calls))

        trace = HarnessTrace(run_id="retry-test")
        messages = []
        answer = run_agent(
            messages, tools, call_model, run_tool,
            lambda _message, _text: None, max_steps=3,
            policy=RuntimePolicy(retry=retry), trace=trace,
        )
        self.assertEqual(answer["content"], "done")
        return calls, messages, trace

    def test_a_retryable_read_runs_again(self):
        calls, messages, trace = self._run(
            "project",
            lambda attempt: (
                {"ok": False, "content": "Temporary browser error.",
                 "code": "transient", "retryable": True}
                if attempt == 1
                else {"ok": True, "content": "Project overview."}
            ),
            RetryPolicy(tool_attempts=2, tool_delay=0.0),
        )
        self.assertEqual(len(calls), 2)
        retries = [
            event for event in trace.events if event.get("kind") == "retry"
        ]
        self.assertEqual(len(retries), 1)
        self.assertFalse(retries[0].get("side_effect"))
        results = [
            event for event in trace.events
            if event.get("kind") == "tool_result"
        ]
        self.assertEqual(results[-1].get("attempts"), 2)
        guidance = [
            message.get("content") for message in messages
            if message.get("role") == "tool"
        ]
        self.assertIn("Project overview.", guidance)

    def test_a_write_is_never_retried_automatically(self):
        calls, _messages, trace = self._run(
            "update_plan",
            lambda _attempt: {
                "ok": False, "content": "Temporary plan error.",
                "code": "transient", "retryable": True,
            },
            RetryPolicy(tool_attempts=3, tool_delay=0.0),
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(
            [event for event in trace.events
             if event.get("kind") == "retry"],
            [])

    def test_tool_retry_budget_is_bounded(self):
        calls, _messages, _trace = self._run(
            "project",
            lambda _attempt: {
                "ok": False, "content": "Still unavailable.",
                "code": "transient", "retryable": True,
            },
            RetryPolicy(tool_attempts=2, tool_delay=0.0),
        )
        self.assertEqual(len(calls), 2)


class HarnessReplayTest(unittest.TestCase):
    def test_repeated_tool_failure_notes_then_stops(self):
        fixture, result, messages, calls, requests, _saved, trace = _replay(
            "repeated_tool_failure.json")
        self.assertTrue(result.get("repeated_failure"))
        self.assertEqual(result["content"], REPEATED_FAILURE_STOP)
        model_calls = [
            call for call in calls
            if not str(call.get("id") or "").startswith("self-nudge-")
        ]
        self.assertEqual(
            len(model_calls), fixture["expected"]["tool_call_count"])
        # The fixture allows six rounds; the guard ends the run after three.
        self.assertEqual(len(requests), 3)
        notes = [
            text for text in _thought_texts(messages)
            if "already tried this exact call" in text
        ]
        self.assertEqual(len(notes), 1)
        self.assertEqual(
            [event.get("reason") for event in trace.events
             if event.get("kind") == "run_end"],
            ["repeated_failure"],
        )
        categories = [
            event.get("category") for event in trace.events
            if event.get("kind") == "tool_result"
        ]
        self.assertEqual(categories[0], fixture["expected"]["category"])

    def test_parallel_calls_stay_in_one_assistant_message(self):
        fixture, result, messages, calls, _requests, saved, _trace = _replay(
            "parallel_tool_calls.json")
        self.assertEqual(result["content"], "finished")
        self.assertEqual(len(calls), fixture["expected"]["tool_call_count"])
        self.assertEqual(len(saved), 1)
        self.assertEqual(len(saved[0]), fixture["expected"]["grouped_tool_calls"])
        grouped = [
            message for message in messages
            if message.get("role") == "assistant"
            and message.get("tool_calls")
        ]
        self.assertEqual(len(grouped), 1)
        self.assertEqual(
            len(grouped[0]["tool_calls"]),
            fixture["expected"]["grouped_tool_calls"],
        )
        self.assertEqual(
            sum(1 for message in messages if message.get("role") == "tool"),
            fixture["expected"]["grouped_tool_calls"],
        )

    def test_final_step_sends_no_tools_and_ignores_its_tool_call(self):
        fixture, result, _messages, calls, requests, _saved, trace = _replay(
            "final_step_tools.json")
        self.assertEqual(result["content"], "finished")
        self.assertEqual(len(calls), fixture["expected"]["tool_call_count"])
        self.assertEqual(requests[-1]["tools"], [])
        self.assertTrue(any(
            event.get("reason") == "step_limit" for event in trace.events))

    def test_three_selector_failures_ask_the_user(self):
        fixture, result, messages, calls, _requests, _saved, trace = _replay(
            "selector_ask.json")
        self.assertEqual(result["content"], "finished")
        names = [call.get("name") for call in calls]
        self.assertEqual(
            names.count("browser_read"),
            fixture["expected"]["selector_probes"],
        )
        self.assertEqual(
            names.count("ask_user"),
            fixture["expected"]["ask_user_calls"],
        )
        ask = next(call for call in calls if call.get("name") == "ask_user")
        self.assertIn("#missing", ask["arguments"]["question"])
        self.assertTrue(any(
            event.get("synthetic") and event.get("kind") == "tool_call"
            for event in trace.events))
        self.assertTrue(any(
            message.get("role") == "tool"
            and "Use the email field" in message.get("content", "")
            for message in messages))


class ReplayShapeTest(unittest.TestCase):
    def test_saved_batch_is_replayed_as_one_grouped_call(self):
        chat = [
            {
                "role": "tool",
                "id": "one",
                "name": "thought",
                "arguments": {"text": "look"},
                "content": "Noted.",
                "status": "done",
                "batch": "7:one",
            },
            {
                "role": "tool",
                "id": "two",
                "name": "inspect",
                "arguments": {"kind": "variable", "path": "email"},
                "content": "string",
                "status": "done",
                "batch": "7:one",
            },
            {
                "role": "tool",
                "id": "three",
                "name": "thought",
                "arguments": {"text": "next"},
                "content": "Noted.",
                "status": "done",
                "batch": "7:three",
            },
        ]
        messages = build_agent_messages(chat)
        grouped = [
            message for message in messages
            if message.get("role") == "assistant"
            and message.get("tool_calls")
        ]
        self.assertEqual(len(grouped), 2)
        self.assertEqual(len(grouped[0]["tool_calls"]), 2)
        self.assertEqual(len(grouped[1]["tool_calls"]), 1)
        self.assertEqual(
            sum(1 for message in messages if message.get("role") == "tool"),
            3,
        )


class PlanToolTest(unittest.TestCase):
    def test_plan_is_validated_and_stored_as_a_tool_result(self):
        prepared = prepare_tool(_window(), "update_plan", {
            "goal": "Add a login flow",
            "steps": [
                {"text": "Probe the email field", "status": "done"},
                {"text": "Build the type action", "status": "in_progress"},
            ],
            "next_step": "Probe the password field",
            "decisions": ["Use CSS selectors"],
            "context": ["email input: #email"],
        })
        self.assertEqual(prepared["kind"], "plan")
        result = execute_tool(_window(), prepared)
        self.assertTrue(result["ok"])
        self.assertIn("Goal: Add a login flow", result["content"])
        self.assertIn("[>] Build the type action", result["content"])
        self.assertIn("email input: #email", result["content"])

    def test_plan_rejects_unknown_step_state(self):
        with self.assertRaises(ToolError):
            prepare_tool(_window(), "update_plan", {
                "goal": "Goal",
                "steps": [{"text": "Step", "status": "almost"}],
            })

    def test_plan_accepts_a_nested_object_or_json_string(self):
        nested = {
            "goal": "Nested goal",
            "steps": [{"text": "Step", "status": "pending"}],
        }
        for arguments in (
            {"plan": nested},
            {"plan": json.dumps(nested)},
        ):
            prepared = prepare_tool(
                _window(), "update_plan", arguments)
            self.assertEqual(prepared["arguments"]["goal"], "Nested goal")

    def test_plan_missing_goal_names_the_flat_shape(self):
        with self.assertRaises(ToolError) as caught:
            prepare_tool(_window(), "update_plan", {"steps": []})
        message = str(caught.exception)
        self.assertIn("goal is required", message)
        self.assertIn("flat object", message)
        self.assertIn("not wrap the fields", message)

    def test_double_encoded_plan_arguments_are_decoded(self):
        raw = json.dumps({"plan": json.dumps({
            "goal": "Encoded goal",
            "steps": [{"text": "Step", "status": "pending"}],
        })})
        prepared = prepare_tool(
            _window(), "update_plan", {"_raw": raw})
        self.assertEqual(prepared["arguments"]["goal"], "Encoded goal")

    def test_malformed_raw_plan_arguments_name_the_flat_shape(self):
        with self.assertRaises(ToolError) as caught:
            prepare_tool(
                _window(), "update_plan", {"_raw": "{not json"})
        message = str(caught.exception)
        self.assertIn("sent as a string", message)
        self.assertIn("flat object", message)
        self.assertIn("not wrap the fields", message)

    def test_plan_spec_documents_the_flat_shape(self):
        specs = {spec["function"]["name"]: spec
                 for spec in tool_specs("build")}
        description = specs["update_plan"]["function"]["description"]
        self.assertIn("flat JSON object", description)
        self.assertIn("do not send a JSON string", description)
        self.assertIn("do not wrap the fields", description)

    def test_update_plan_is_offered_in_build_mode_only(self):
        build = {spec["function"]["name"] for spec in tool_specs("build")}
        agent = {spec["function"]["name"] for spec in tool_specs("agent")}
        self.assertIn("update_plan", build)
        self.assertNotIn("update_plan", agent)


class ActionProbeTest(unittest.TestCase):
    def test_action_probe_returns_one_runnable_command(self):
        result = _action_catalog(_window(), {"name": "Open_URL"})
        call = result["run_command_call"]
        self.assertEqual(call["tool"], "run_command")
        command = call["command"]
        self.assertIn("actions\\add\\Open_URL", command)
        self.assertNotIn("\\\\", command)

    def test_default_catalog_is_a_compact_name_list(self):
        result = _action_catalog(_window(), {})
        first = result["groups"][0]["actions"][0]
        self.assertIsInstance(first, str)
        self.assertNotIsInstance(first, dict)

    def test_query_returns_a_compact_action_list(self):
        result = _action_catalog(_window(), {"query": "click"})
        self.assertGreater(result["total"], 0)
        self.assertLessEqual(result["returned"], 30)
        self.assertTrue(result["actions"])
        self.assertNotIn("required_settings", result["actions"][0])

    def test_edit_probe_returns_current_values_and_an_edit_command(self):
        window = _window(actions=[{
            "id": "a1",
            "name": "Open_URL",
            "url": "https://example.com",
            "children": [],
        }])
        result = _action_catalog(window, {"id": "a1"})
        self.assertEqual(result["current_settings"]["url"],
                         "https://example.com")
        self.assertIn("actions\\edit\\a1", result["run_command_call"]["command"])


class HelpToolTest(unittest.TestCase):
    def _content(self, window=None, **arguments):
        window = window or _window()
        prepared = prepare_tool(window, "help", arguments)
        return execute_tool(window, prepared)["content"]

    def test_action_help_is_compact_text_with_raw_backslashes(self):
        content = self._content(id="actions/execute", action="Open_URL")
        self.assertIn("Command: actions\\execute", content)
        self.assertIn("actions\\execute\\Open_URL\\url=", content)
        self.assertIn("Required settings:", content)
        self.assertNotIn("\\\\", content)
        self.assertNotIn('"action_help"', content)
        self.assertNotIn("retry_attempts", content)
        self.assertLess(len(content), 1500)

    def test_advanced_settings_are_opt_in(self):
        content = self._content(
            id="actions/execute", action="Open_URL", advanced=True)
        self.assertIn("retry_attempts", content)
        self.assertIn("retry_delay", content)

    def test_add_help_offers_the_matching_execute_now_line(self):
        content = self._content(id="actions/add", action="Open_URL")
        self.assertIn(
            r"Run now (does not save): actions\execute\Open_URL", content)
        self.assertIn("does not run it", content)
        self.assertIn("does not save a card", content)

    def test_an_action_name_in_id_is_explained_not_run(self):
        content = self._content(id="Wait")
        self.assertIn("Wait is an action name, not a command.", content)
        self.assertIn("Run it now (does not save): actions\\execute\\Wait",
                      content)
        self.assertIn("Save it (does not run): actions\\add\\Wait", content)
        self.assertNotIn("Wait_for_Element_Visible", content)

    def test_a_block_action_in_id_gets_no_execute_line(self):
        content = self._content(id="While_Loop")
        self.assertIn("While_Loop is an action name, not a command.", content)
        self.assertIn("Save it (does not run): actions\\add\\While_Loop",
                      content)
        self.assertNotIn("Run it now", content)
        self.assertIn("block action", content)

    def test_help_hints_put_the_command_in_id_and_action_in_action(self):
        content = self._content(group="AI")
        self.assertIn("id=actions\\execute", content)
        self.assertIn("action=<name>", content)
        self.assertIn("An action name in id is explained", self._content())

    def test_a_double_escaped_command_id_is_recovered(self):
        content = self._content(id=r"actions\\execute")
        self.assertIn("Command: actions\\execute", content)
        self.assertNotIn("There is no agent command", content)

    def test_command_help_shows_ordered_steps(self):
        content = self._content(id="actions/add")
        self.assertIn("Command: actions\\add", content)
        self.assertIn("Steps:", content)
        self.assertIn("actions\\add\\<action name>", content)
        self.assertNotIn('"steps"', content)
        self.assertLess(len(content), 1200)

    def test_edit_help_shows_current_settings(self):
        window = _window(actions=[{
            "id": "a1",
            "name": "Open_URL",
            "url": "https://example.com/old",
            "children": [],
        }])
        content = self._content(
            window, id="actions/edit", action="a1")
        self.assertIn("Current settings:", content)
        self.assertIn("url: https://example.com/old", content)
        self.assertIn("Pass only the settings that should change", content)

    def test_bare_help_is_a_command_index(self):
        content = self._content()
        self.assertIn("Agent commands:", content)
        self.assertIn("actions\\add — Add an action", content)
        self.assertIn("Quick start: navigate now", content)
        self.assertIn(r"actions\execute\Open_URL", content)
        self.assertNotIn('"commands"', content)
        self.assertLess(len(content), 2500)

    def test_help_query_lists_action_names(self):
        content = self._content(query="click")
        self.assertIn("Action catalog:", content)
        self.assertIn("Press_Element", content)
        self.assertNotIn('"actions"', content)
        self.assertNotIn("required_settings", content)
        self.assertLess(len(content), 1600)

    def test_help_group_lists_exactly_the_group(self):
        content = self._content(group="AI")
        self.assertIn("Prompt_AI", content)
        self.assertIn("Extract_Fields_with_AI", content)
        self.assertNotIn("Wait_for_", content)
        self.assertLess(len(content), 800)

    def test_help_synonym_retries_the_catalog(self):
        content = self._content(query="sleep")
        self.assertIn("Wait", content)
        self.assertIn('No direct matches for "sleep"', content)
        self.assertLess(len(content), 1600)

    def test_unknown_query_gets_a_near_action_suggestion(self):
        content = self._content(query="ChatGPT")
        self.assertIn("No action names matched", content)
        self.assertIn("Prompt_AI", content)
        self.assertIn("Did you mean", content)

    def test_unknown_action_suggests_a_near_name_and_help_query(self):
        content = self._content(id="actions/add", action="Ask_AI")
        self.assertIn('There is no action called "Ask_AI"', content)
        self.assertIn("Prompt_AI", content)
        self.assertIn("help query=Ask_AI", content)

    def test_empty_project_search_points_to_the_action_catalog(self):
        window = _window()
        prepared = prepare_tool(
            window, "project", {"op": "search", "query": "Sleep"})
        content = execute_tool(window, prepared)["content"]
        self.assertIn("No saved project entries match", content)
        self.assertIn("help query=", content)
        self.assertNotIn("Use inspect with kind=action", content)

    def test_help_spec_exposes_catalog_filters(self):
        specs = {spec["function"]["name"]: spec
                 for spec in tool_specs("build")}
        props = specs["help"]["function"]["parameters"]["properties"]
        self.assertIn("query", props)
        self.assertIn("group", props)


class PromptAndCompactionTest(unittest.TestCase):
    def test_prompts_use_single_backslashes(self):
        for prompt in (DEFAULT_BUILD_PROMPT, DEFAULT_AGENT_PROMPT):
            self.assertNotIn("\\\\", prompt)
            for internal in (
                    "actions/", "variables/", "settings/", "subflows/",
                    "edit/", "run/"):
                self.assertNotIn(internal, prompt)
        for spec in tool_specs("build"):
            self.assertNotIn(
                "\\\\", spec["function"].get("description", ""))

    def test_build_prompt_uses_the_programming_mental_model(self):
        self.assertIn("Treat the project as a small typed program",
                      DEFAULT_BUILD_PROMPT)
        self.assertIn("An action is a predefined library function",
                      DEFAULT_BUILD_PROMPT)
        self.assertIn("A subflow is a function you define",
                      DEFAULT_BUILD_PROMPT)
        self.assertIn("`Call_Subflow` calls it", DEFAULT_BUILD_PROMPT)
        self.assertIn("subflows\\extract` is a refactor", DEFAULT_BUILD_PROMPT)
        self.assertIn("escape hatches, not the default", DEFAULT_BUILD_PROMPT)
        self.assertIn("Before the first `run_command`", DEFAULT_BUILD_PROMPT)
        self.assertIn("A selectorless `browser_read` is a survey",
                      DEFAULT_BUILD_PROMPT)
        self.assertIn("Do not run a page survey", DEFAULT_BUILD_PROMPT)

    def test_build_and_agent_prompts_require_visible_thoughts(self):
        for prompt in (DEFAULT_BUILD_PROMPT, DEFAULT_AGENT_PROMPT):
            self.assertIn("`thought` is a real tool call", prompt)
        self.assertIn(
            "All tools are available from the first round",
            DEFAULT_BUILD_PROMPT)
        self.assertIn("before every `run_command`", DEFAULT_BUILD_PROMPT)
        self.assertIn("before every `run_command`", DEFAULT_AGENT_PROMPT)
        self.assertIn("after a failed or surprising result",
                      DEFAULT_BUILD_PROMPT)
        for prompt in (DEFAULT_BUILD_PROMPT, DEFAULT_AGENT_PROMPT):
            self.assertIn("without a thought gets a reminder", prompt)

    def test_prompts_keep_planning_out_of_assistant_content(self):
        for prompt in (DEFAULT_BUILD_PROMPT, DEFAULT_AGENT_PROMPT):
            self.assertIn("# Response style", prompt)
            self.assertIn("not a scratchpad", prompt)
            self.assertIn('"I\'ll call..."', prompt)
            self.assertIn("do not narrate the call first", prompt)

    def test_prompts_make_working_time_messages_a_priority(self):
        for prompt in (DEFAULT_BUILD_PROMPT, DEFAULT_AGENT_PROMPT):
            self.assertIn("# Messages while you work", prompt)
            self.assertIn("highest priority", prompt)
            self.assertIn("do not keep following the old step", prompt)
            self.assertIn(
                "sent this message while you were working",
                MID_RUN_USER_PREFIX)

    def test_prompts_offer_screenshots_when_dom_is_obfuscated(self):
        for prompt in (DEFAULT_BUILD_PROMPT, DEFAULT_AGENT_PROMPT):
            self.assertIn("browser_read` op=screenshot", prompt)
            self.assertIn("heavily obfuscated", prompt)
            self.assertIn("If your model can see images", prompt)

    def test_help_rendering_never_escapes_command_ids(self):
        # A JSON fallback turns ``edit\undo`` into ``edit\\undo`` in the text
        # the model reads.  It then copies the double backslash and the next
        # call misses the command.
        for command_id in AGENT_COMMAND_IDS:
            result = _execute_help(
                None, {"id": _public_command_id(command_id)})
            text = _render_help(result)
            self.assertNotIn("\\\\", text, command_id)
            for internal in (
                    "actions/", "variables/", "settings/", "subflows/",
                    "edit/", "run/"):
                self.assertNotIn(internal, text, command_id)
        for arguments in (
                {"id": r"actions\execute", "action": "Open_URL"},
                {"id": r"actions\add", "action": "Open_URL"}):
            text = _render_help(_execute_help(None, arguments))
            self.assertNotIn("\\\\", text, arguments)
            self.assertIn("actions\\", text)

    def test_tool_descriptions_only_use_public_command_ids(self):
        def strings(value):
            if isinstance(value, str):
                yield value
            elif isinstance(value, dict):
                for item in value.values():
                    yield from strings(item)
            elif isinstance(value, (list, tuple)):
                for item in value:
                    yield from strings(item)

        for mode in ("build", "agent"):
            for spec in tool_specs(mode):
                for text in strings(spec):
                    for internal in (
                            "actions/", "variables/", "settings/",
                            "subflows/", "edit/", "run/"):
                        self.assertNotIn(
                            internal, text, spec["function"].get("name"))

    def test_prompts_seed_common_actions_and_the_two_miss_ask_rule(self):
        for prompt in (DEFAULT_BUILD_PROMPT, DEFAULT_AGENT_PROMPT):
            self.assertIn("help query=", prompt)
            self.assertIn("If two action lookups", prompt)
            self.assertIn("ask_user", prompt)
        self.assertIn("Common actions:", DEFAULT_BUILD_PROMPT)
        self.assertIn("Open_URL", DEFAULT_BUILD_PROMPT)
        self.assertIn("Prompt_AI", DEFAULT_BUILD_PROMPT)
        self.assertIn("compare the selected tab URL", DEFAULT_BUILD_PROMPT)
        self.assertIn("Compare the URL with the request", DEFAULT_AGENT_PROMPT)
        self.assertIn(r"actions\execute\Open_URL", DEFAULT_BUILD_PROMPT)
        self.assertIn("`actions\\add` does not run the action", DEFAULT_BUILD_PROMPT)
        self.assertIn("`id` is a command id, not an action name",
                      DEFAULT_BUILD_PROMPT)
        self.assertIn("`run_command` and `browser_read` are tools",
                      DEFAULT_BUILD_PROMPT)
        self.assertIn("`Open_URL` is an action name", DEFAULT_BUILD_PROMPT)
        self.assertIn("A bare action name is not a command",
                      DEFAULT_BUILD_PROMPT)
        self.assertIn(
            "Live runs: use these to navigate or test without changing "
            "the project", DEFAULT_BUILD_PROMPT)
        self.assertIn("Project writes: these mutate the project",
                      DEFAULT_BUILD_PROMPT)
        self.assertIn("Do not use `actions\\add` to navigate or test",
                      DEFAULT_BUILD_PROMPT)
        self.assertIn("do not add it just to test it", DEFAULT_BUILD_PROMPT)
        self.assertIn("variables\\add", DEFAULT_BUILD_PROMPT)
        self.assertIn("settings\\set", DEFAULT_BUILD_PROMPT)
        self.assertIn("subflows\\new", DEFAULT_BUILD_PROMPT)
        self.assertIn("To navigate live or test an action",
                      DEFAULT_AGENT_PROMPT)
        self.assertIn("does not change the project", DEFAULT_AGENT_PROMPT)
        self.assertIn(
            "Before the probe, call `thought` and name exactly what you are "
            "looking for", DEFAULT_BUILD_PROMPT)
        self.assertIn(
            'a thought that only says "probe the page" is not enough',
            DEFAULT_BUILD_PROMPT)
        self.assertIn(
            "Before probing for an element, call `thought`",
            DEFAULT_AGENT_PROMPT)

    def test_the_thought_tool_explains_when_to_use_it(self):
        thought = next(
            spec["function"] for spec in tool_specs("build")
            if spec["function"]["name"] == "thought")
        self.assertIn("user-visible thought", thought["description"])
        self.assertIn("before each state-changing run_command",
                      thought["description"])
        self.assertIn("without a thought gets a reminder",
                      thought["description"])
        self.assertIn("before every browser_read", thought["description"])
        self.assertIn("candidate selector", thought["description"])
        browser = next(
            spec["function"] for spec in tool_specs("build")
            if spec["function"]["name"] == "browser_read")
        self.assertIn("Before a dom or text element probe",
                      browser["description"])

    def test_a_run_of_silent_calls_gets_a_thought_reminder(self):
        guard = ThoughtNudgeGuard(3)
        self.assertIsNone(guard.observe({"name": "browser_read"}))
        self.assertIsNone(guard.observe({"name": "inspect"}))
        self.assertEqual(
            guard.observe({"name": "browser_read"}), THOUGHT_NUDGE_NOTE)
        self.assertIsNone(guard.observe({"name": "thought"}))
        self.assertIsNone(guard.observe({"name": "browser_read"}))

    def test_the_default_thought_nudge_waits_for_ten_calls(self):
        guard = ThoughtNudgeGuard()
        for _index in range(9):
            self.assertIsNone(guard.observe({"name": "inspect"}))
        self.assertEqual(
            guard.observe({"name": "inspect"}), THOUGHT_NUDGE_NOTE)

    def test_context_names_variable_types_and_subflow_inputs(self):
        prompt = build_system_prompt(_window(
            variables={"email": "a@example.com", "attempts": 2},
            subflows=[{
                "name": "Login",
                "variables": {"email": "a@example.com"},
                "subflow_inputs": ["email"],
                "actions": [],
            }],
        ), "build")
        self.assertIn("- Variable types:", prompt)
        self.assertIn("- Subflows: Login(email:text)", prompt)

    def test_compaction_preserves_the_latest_plan_in_the_middle(self):
        chat = [
            {"role": "user", "content": "Build a login automation."},
        ]
        chat.extend(
            {"role": "assistant", "content": "filler " * 120}
            for _ in range(8)
        )
        chat.append({
            "role": "tool",
            "name": "update_plan",
            "arguments": {
                "goal": "Keep the plan",
                "steps": [{"text": "Probe", "status": "in_progress"}],
            },
            "content": "Goal: Keep the plan\nNext step: probe the email field",
        })
        chat.extend(
            {"role": "assistant", "content": "newer " * 120}
            for _ in range(8)
        )
        transcript = transcript_for_summary(chat, 900)
        self.assertIn("Tool: update_plan", transcript)
        self.assertIn("Keep the plan", transcript)
        for heading in (
            "## Goal and constraints",
            "## Plan and progress",
            "## Next step",
            "## Decisions",
            "## Probed context",
        ):
            self.assertIn(heading, SUMMARY_SYSTEM_PROMPT)

    def test_compacted_chat_still_starts_with_the_system_prompt(self):
        chat = [
            summary_message("## Goal and constraints\nKeep the login flow."),
            {"role": "user", "content": "Continue."},
        ]
        messages = build_agent_messages(chat, "SYSTEM INSTRUCTIONS")
        self.assertEqual(messages[0], {
            "role": "system", "content": "SYSTEM INSTRUCTIONS",
        })
        self.assertEqual(messages[1]["role"], "user")
        self.assertIn("Keep the login flow", messages[1]["content"])


if __name__ == "__main__":
    unittest.main()
