# -*- coding: utf-8 -*-
"""Typed contracts, policy, hashing, events, logging and trace storage."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from isoxya.ai.agent.loop import run_agent
from isoxya.ai.config import DEFAULT_AI_CONFIG, normalize_config
from isoxya.ai.errors import (
    ToolErrorCode, coerce_tool_result, infer_error_code, result_category,
)
from isoxya.ai.events import (
    JsonlEventSink, MemoryEventSink, NullSink, RunEvent, safe_add,
)
from isoxya.ai.harness import HarnessTrace, classify_tool_result
from isoxya.ai.runtime.config import (
    Budget, GuardPolicy, RuntimePolicy, RunContext, normalize_policy,
    policy_from_config, validate_rounds,
)
from isoxya.ai.runtime.hashing import (
    hash_arguments, hash_config, hash_prompt, hash_tool_schema, stable_hash,
)
from isoxya.ai.runtime.trace_store import TraceStore
from isoxya.app.logging import RedactingFormatter, configure_logging, get_logger
from isoxya.secrets import forget_secret, remember_secret


class ToolResultTest(unittest.TestCase):
    def test_legacy_fields_and_indexing_still_work(self):
        result = coerce_tool_result({
            "ok": True,
            "content": "started",
            "await_run": True,
        })
        self.assertTrue(result.ok)
        self.assertEqual(result["content"], "started")
        self.assertTrue(result.get("await_run"))
        self.assertEqual(result.as_dict()["await_run"], True)
        self.assertIn("await_run", result)

    def test_failure_text_maps_to_a_typed_code(self):
        result = coerce_tool_result({
            "ok": False,
            "content": "The selector is required.",
        })
        self.assertEqual(result.code, ToolErrorCode.INVALID_ARGUMENTS)
        self.assertEqual(
            classify_tool_result(result), "invalid_call")
        self.assertEqual(
            result_category(result), "invalid_call")

    def test_unknown_error_is_internal_not_success(self):
        result = coerce_tool_result({"ok": False, "content": "huh"})
        self.assertEqual(result.code, ToolErrorCode.INTERNAL)
        self.assertFalse(result.ok)
        self.assertEqual(
            infer_error_code("There is no action with the id x"),
            ToolErrorCode.WRONG_TOOL)

    def test_strings_are_successes(self):
        result = coerce_tool_result("done")
        self.assertTrue(result.ok)
        self.assertEqual(result.code, ToolErrorCode.OK)


class PolicyTest(unittest.TestCase):
    def test_negative_rounds_are_rejected(self):
        with self.assertRaises(ValueError):
            validate_rounds(-1)
        with self.assertRaises(ValueError):
            normalize_policy({"max_rounds": -1})

    def test_policy_reads_bool_and_guard_settings(self):
        policy = policy_from_config({
            "max_rounds": 6,
            "repeat_failure_note_after": 2,
            "repeat_failure_stop_after": 4,
            "thought_required_before_write": "false",
            "allow_unlimited_steps": True,
            "transient_execute_limit": 4,
            "transient_failure_limit": 3,
            "transient_repeat_limit": 5,
        })
        self.assertEqual(policy.budget.max_rounds, 6)
        self.assertEqual(policy.guards.repeat_failure_stop_after, 4)
        self.assertFalse(policy.guards.thought_required_before_write)
        self.assertTrue(policy.guards.allow_unlimited_steps)
        self.assertEqual(policy.guards.transient_execute_limit, 4)
        self.assertEqual(policy.guards.transient_failure_limit, 3)
        self.assertEqual(policy.guards.transient_repeat_limit, 5)

    def test_config_normalizes_new_policy_keys(self):
        config = normalize_config({
            "max_rounds": 8,
            "max_run_tokens": -5,
            "trace_persist": "yes",
            "repeat_failure_note_after": 5,
            "repeat_failure_stop_after": 5,
            "log_level": "verbose",
        })
        self.assertEqual(config["max_rounds"], 8)
        self.assertEqual(config["max_run_tokens"], 0)
        self.assertTrue(config["trace_persist"])
        self.assertGreater(
            config["repeat_failure_stop_after"],
            config["repeat_failure_note_after"])
        self.assertEqual(config["log_level"], "INFO")
        with self.assertRaises(ValueError):
            normalize_config({"max_rounds": -2})
        self.assertIn("max_run_seconds", DEFAULT_AI_CONFIG)

    def test_hashes_ignore_configuration_order_and_api_key(self):
        first = {"b": 2, "a": 1, "api_key": "secret"}
        second = {"a": 1, "b": 2, "api_key": "different"}
        self.assertEqual(hash_config(first), hash_config(second))
        self.assertNotIn("secret", hash_config(first))
        self.assertEqual(
            hash_arguments({"a": 1, "b": 2}),
            hash_arguments({"b": 2, "a": 1}))
        self.assertEqual(hash_prompt([
            {"role": "system", "content": "rules"},
        ]), hash_prompt("rules"))
        self.assertEqual(
            hash_tool_schema([{"name": "a"}]),
            stable_hash([{"name": "a"}]))

    def test_run_context_carries_stable_hashes(self):
        context = RunContext.create(
            "run-1",
            config={"provider": "local", "model": "m", "api_key": "x"},
            mode="build",
            messages=[{"role": "system", "content": "rules"}],
            tools=[{"name": "tool"}],
        )
        self.assertEqual(context.run_id, "run-1")
        self.assertTrue(context.config_hash.startswith("sha256:"))
        self.assertEqual(
            context.prompt_hash,
            hash_prompt([{"role": "system", "content": "rules"}]))
        self.assertNotIn("x", context.config_hash)

    def test_policy_validation_rejects_bad_guard_order(self):
        with self.assertRaises(ValueError):
            normalize_policy(RuntimePolicy(guards=GuardPolicy(
                repeat_failure_note_after=4,
                repeat_failure_stop_after=3,
            )))
        policy = RuntimePolicy(
            budget=Budget(max_rounds=0, max_run_seconds=60),
            guards=GuardPolicy(allow_unlimited_steps=True))
        self.assertEqual(normalize_policy(policy), policy)


class EventTest(unittest.TestCase):
    def test_memory_sink_redacts_and_caps(self):
        sink = MemoryEventSink("run", max_events=3)
        for number in range(5):
            sink.add("tool_result", step=number, api_key="hunter2")
        self.assertLessEqual(len(sink.events), 3)
        self.assertNotIn("hunter2", json.dumps(sink.events))
        self.assertEqual(sink.run_id, "run")

    def test_run_event_shape_is_versioned(self):
        event = RunEvent(seq=1, kind="run_start", at=1.5, data={"x": 1})
        data = event.as_dict("run")
        self.assertEqual(data["version"], 2)
        self.assertEqual(data["run_id"], "run")
        self.assertEqual(data["x"], 1)

    def test_jsonl_sink_round_trips_and_stays_bounded(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "trace.jsonl")
            sink = JsonlEventSink(path, run_id="run", max_bytes=1024)
            for number in range(40):
                sink.add("tool_result", step=number, content="x" * 100)
            events = sink.as_events()
            self.assertTrue(events)
            self.assertLessEqual(os.path.getsize(path), 1024 + 200)
            self.assertEqual(events[-1]["run_id"], "run")

    def test_jsonl_size_cap_keeps_the_newest_run_end(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "trace.jsonl")
            sink = JsonlEventSink(path, run_id="run", max_bytes=1024)
            sink.add("run_end", reason="old")
            for number in range(30):
                sink.add("tool_result", step=number, content="x" * 100)
            sink.add("run_end", reason="answer")
            events = sink.as_events()
            self.assertEqual(events[-1]["kind"], "run_end")
            self.assertEqual(events[-1]["reason"], "answer")
            self.assertLessEqual(os.path.getsize(path), 1024 + 200)

    def test_safe_add_returns_the_failure_instead_of_raising(self):
        class Broken:
            def add(self, kind, **data):
                raise RuntimeError("disk full")

        self.assertIsInstance(safe_add(Broken(), "run_start"), RuntimeError)
        self.assertIsNone(safe_add(NullSink(), "run_start"))

    def test_trace_store_saves_and_loads_redacted_events(self):
        with tempfile.TemporaryDirectory() as directory:
            store = TraceStore(directory, retain_runs=2)
            trace = HarnessTrace("run-1")
            trace.add("tool_result", content="ok", api_key="hunter2")
            trace.add(
                "model_request",
                messages=[{"role": "user", "content": "private plan"}],
                tools=[{"type": "function",
                        "function": {"name": "run_command"}}],
            )
            path = store.save_trace(trace)
            events = store.load(path)
            self.assertEqual(events[0]["kind"], "tool_result")
            self.assertEqual(events[0]["api_key"], "***")
            request = events[1]
            self.assertNotIn("messages", request)
            self.assertEqual(request["message_count"], 1)
            self.assertEqual(request["roles"], ["user"])
            self.assertEqual(request["tool_names"], ["run_command"])
            self.assertNotIn("private plan", Path(path).read_text())

    def test_trace_store_can_keep_full_requests_for_local_debugging(self):
        with tempfile.TemporaryDirectory() as directory:
            store = TraceStore(directory)
            trace = HarnessTrace("run-2")
            trace.add(
                "model_request",
                messages=[{"role": "user", "content": "debug me"}],
                tools=[],
            )
            path = store.save_trace(trace, full=True)
            events = store.load(path)
            self.assertEqual(
                events[0]["messages"][0]["content"], "debug me")

    def test_trace_store_prunes_old_files(self):
        with tempfile.TemporaryDirectory() as directory:
            store = TraceStore(directory, retain_runs=1)
            for number in range(3):
                path = os.path.join(directory, f"trace-{number}.jsonl")
                Path(path).write_text("{}\n", encoding="utf-8")
            removed = store.prune()
            self.assertEqual(len(removed), 2)


class LoopDiagnosticsTest(unittest.TestCase):
    def test_a_broken_trace_sink_does_not_break_the_run(self):
        class Broken:
            def add(self, kind, **data):
                raise RuntimeError("sink failed")

        calls = {"count": 0}

        def call_model(messages, tools, on_chunk, should_stop):
            calls["count"] += 1
            if calls["count"] == 1:
                return {"content": "", "tool_calls": [{
                    "id": "c1", "name": "thought",
                    "arguments": {"text": "check"},
                }]}
            return {"content": "finished"}

        result = run_agent(
            [{"role": "user", "content": "go"}],
            [{"type": "function", "function": {"name": "thought"}}],
            call_model,
            lambda call: {"ok": True, "content": "ok"},
            lambda _message, _text: None,
            max_steps=3,
            trace=Broken(),
        )
        self.assertEqual(result["content"], "finished")

    def test_run_start_and_end_are_typed_events(self):
        trace = HarnessTrace("run")
        result = run_agent(
            [{"role": "user", "content": "go"}],
            [{"type": "function", "function": {"name": "thought"}}],
            lambda messages, tools, on_chunk, should_stop: {
                "content": "finished"},
            lambda call: {"ok": True, "content": "ok"},
            lambda _message, _text: None,
            max_steps=2,
            trace=trace,
        )
        self.assertEqual(result["content"], "finished")
        kinds = [event["kind"] for event in trace.events]
        self.assertEqual(kinds[0], "run_start")
        self.assertEqual(kinds[-1], "run_end")
        self.assertIn("policy", trace.events[0])
        self.assertEqual(trace.events[-1]["reason"], "answer")

    def test_provider_usage_is_recorded_on_the_response(self):
        trace = HarnessTrace("usage")
        run_agent(
            [{"role": "user", "content": "go"}],
            [],
            lambda messages, tools, on_chunk, should_stop: {
                "content": "finished",
                "usage": {
                    "total_tokens": 12,
                    "prompt_tokens": 9,
                    "completion_tokens": 3,
                },
            },
            lambda call: {"ok": True, "content": "ok"},
            lambda _message, _text: None,
            max_steps=2,
            trace=trace,
        )
        response = next(
            event for event in trace.events
            if event["kind"] == "model_response")
        self.assertEqual(response["usage"]["total"], 12)
        self.assertEqual(response["used"], 12)
        end = next(
            event for event in reversed(trace.events)
            if event["kind"] == "run_end")
        self.assertEqual(end["used"], 12)


class LoggingTest(unittest.TestCase):
    def test_formatter_redacts_text(self):
        remember_secret("hunter2")
        self.addCleanup(forget_secret, "hunter2")
        formatter = RedactingFormatter("%(message)s")
        record = __import__("logging").LogRecord(
            "isoxya.test", 20, __file__, 1,
            "token=secret api_key=hunter2", (), None)
        text = formatter.format(record)
        self.assertNotIn("hunter2", text)

    def test_configure_logging_writes_a_redacted_file(self):
        remember_secret("hunter2")
        self.addCleanup(forget_secret, "hunter2")
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "logs", "isoxya.log")
            logger = configure_logging(path=path)
            self.addCleanup(self._reset_logger)
            logger.warning("api_key=hunter2 visible")
            for handler in logger.handlers:
                handler.flush()
            text = Path(path).read_text(encoding="utf-8")
            self.assertIn("visible", text)
            self.assertNotIn("hunter2", text)
            self.assertEqual(get_logger("x").name, "isoxya.x")

    def test_ai_error_paths_do_not_print(self):
        root = Path(__file__).resolve().parents[2]
        for relative in (
            "isoxya/ai/browser/dialog.py",
            "isoxya/ui/ai/run.py",
            "isoxya/ui/ai/chat_view.py",
            "isoxya/ui/ai/approvals.py",
            "isoxya/ui/ai/markdown.py",
            "isoxya/ui/ai/markdown_view.py",
            "isoxya/ui/ai/transcript.py",
            "isoxya/settings/storage.py",
        ):
            source = (root / relative).read_text(encoding="utf-8")
            self.assertNotIn("print(", source, relative)

    @staticmethod
    def _reset_logger():
        import logging
        logger = logging.getLogger("isoxya")
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            try:
                handler.close()
            except Exception:
                pass
        logger.addHandler(logging.NullHandler())
