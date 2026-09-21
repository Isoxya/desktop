# -*- coding: utf-8 -*-
"""Manual Retry resumes the failed action inside its enclosing block."""

import queue
import unittest

from webstudio.actions.registry import action, new_action
from webstudio.actions.runtime.conditions import evaluate_condition
from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.actions.runtime.interpreter import execute_actions, resume_actions
from webstudio.actions.spec import ActionSpec

CALLS = {}
FAILED = set()
LOG = []


def _flaky(ctx):
    """A test action that can fail once, then succeed on Retry."""
    key = str(ctx.action.get("test_id") or "")
    attempt = CALLS.get(key, 0) + 1
    CALLS[key] = attempt
    LOG.append((key, attempt))
    when = str(ctx.action.get("fail_when") or "")
    should_fail = (True if not when else bool(
        evaluate_condition(when, ctx.runtime_vars, ctx.pw)))
    try:
        limit = int(ctx.action.get("fail_times", "1"))
    except (TypeError, ValueError):
        limit = 1
    if should_fail and key not in FAILED and attempt <= limit:
        FAILED.add(key)
        raise ActionError("transient failure", code="timeout",
                          retryable=True)


def _marker(ctx):
    LOG.append((str(ctx.action.get("test_id") or ""), 0))


action(ActionSpec("Test_Nested_Flaky", "Scripting", "Test helper.", ()),
       run=_flaky)
action(ActionSpec("Test_Nested_Marker", "Organization", "Test helper.", ()),
       run=_marker)


class FakeWindow:
    def __init__(self):
        self.webdriver_config = {"wait_timeout": 1}
        self.default_webdriver_config = {"max_loop_iterations": 10000}
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False
        self.subflows = []

    def check_pause_and_stop(self):
        return self.stop_requested


def make(name, **settings):
    item = new_action(name)
    item.update(settings)
    return item


def count(key):
    return sum(1 for name, _ in LOG if name == key)


class NestedRetryTest(unittest.TestCase):
    def setUp(self):
        CALLS.clear()
        FAILED.clear()
        LOG.clear()
        self.window = FakeWindow()
        self.variables = {}

    def run_actions(self, actions, **kwargs):
        return execute_actions(
            self.window, actions, self.variables, None, **kwargs)

    def test_retry_failed_action_inside_if(self):
        actions = [
            make("Set_Variable", assignment="before = yes"),
            make("If_Condition", condition="true", children=[
                make("Set_Variable", assignment="first = yes"),
                make("Test_Nested_Flaky", test_id="if"),
                make("Set_Variable", assignment="second = yes"),
            ]),
            make("Set_Variable", assignment="after = yes"),
        ]
        with self.assertRaises(ActionError) as raised:
            self.run_actions(actions)

        error = raised.exception
        self.assertEqual(error.failed_path, "1.1")
        self.assertEqual(error.failed_action.get("name"), "Test_Nested_Flaky")
        self.assertEqual(count("if"), 1)

        resume_actions(error.retry_continuation)

        self.assertEqual(count("if"), 2)
        self.assertEqual(self.variables["before"], "yes")
        self.assertEqual(self.variables["first"], "yes")
        self.assertEqual(self.variables["second"], "yes")
        self.assertEqual(self.variables["after"], "yes")

    def test_retry_failed_action_inside_try(self):
        actions = [
            make("Try_Catch", children=[
                make("Set_Variable", assignment="first = yes"),
                make("Test_Nested_Flaky", test_id="try"),
                make("Set_Variable", assignment="second = yes"),
            ]),
            make("Finally_Block", children=[
                make("Test_Nested_Marker", test_id="finally"),
            ]),
            make("Set_Variable", assignment="after = yes"),
        ]
        with self.assertRaises(ActionError) as raised:
            self.run_actions(actions)

        error = raised.exception
        self.assertEqual(error.failed_path, "0.1")
        # Cleanup already ran on the failed attempt; Retry must not replay it.
        self.assertEqual(count("finally"), 1)

        resume_actions(error.retry_continuation)

        self.assertEqual(count("try"), 2)
        self.assertEqual(count("finally"), 1)
        self.assertEqual(self.variables["first"], "yes")
        self.assertEqual(self.variables["second"], "yes")
        self.assertEqual(self.variables["after"], "yes")

    def test_retry_failed_action_inside_loop(self):
        actions = [
            make("Repeat_Loop", count="3", children=[
                make("Math_Operation", assignment="starts = @starts + 1"),
                make("Math_Operation", assignment="i = @i + 1"),
                make("Test_Nested_Flaky", test_id="loop",
                     fail_when="@i == 2", fail_times="99"),
                make("Math_Operation", assignment="n = @n + 1"),
            ]),
            make("Set_Variable", assignment="after = yes"),
        ]
        self.variables = {"i": 0, "n": 0, "starts": 0}
        with self.assertRaises(ActionError) as raised:
            self.run_actions(actions)

        error = raised.exception
        self.assertEqual(error.failed_path, "0.2")
        self.assertEqual(self.variables["i"], 2)
        self.assertEqual(self.variables["n"], 1)
        self.assertEqual(count("loop"), 2)

        resume_actions(error.retry_continuation)

        # Only the failed iteration resumes: one extra body start and one
        # extra failure-action call, then the last iteration runs once.
        self.assertEqual(self.variables["starts"], 3)
        self.assertEqual(self.variables["i"], 3)
        self.assertEqual(self.variables["n"], 3)
        self.assertEqual(count("loop"), 4)
        self.assertEqual(self.variables["after"], "yes")

    def test_retry_failed_action_inside_subflow(self):
        subflow = {
            "id": "demo",
            "name": "Demo",
            "loaded": True,
            "variables": {},
            "actions": [
                make("Test_Nested_Marker", test_id="subflow-start"),
                make("Test_Nested_Flaky", test_id="subflow"),
                make("Set_Variable", assignment="inner_second = yes"),
            ],
        }
        self.window.subflows = [subflow]
        actions = [
            make("Set_Variable", assignment="before = yes"),
            make("Call_Subflow", subflow="Demo"),
            make("Set_Variable", assignment="after = yes"),
        ]
        with self.assertRaises(ActionError) as raised:
            self.run_actions(actions)

        error = raised.exception
        self.assertEqual(error.failed_path, "1.1")

        resume_actions(error.retry_continuation)

        self.assertEqual(count("subflow-start"), 1)
        self.assertEqual(count("subflow"), 2)
        self.assertEqual(self.variables["before"], "yes")
        self.assertEqual(self.variables["after"], "yes")

    def test_automatic_retry_inside_block(self):
        actions = [
            make("If_Condition", condition="true", children=[
                make("Test_Nested_Flaky", test_id="auto",
                     retry_attempts="1", retry_unsafe=True,
                     retry_on="timeout"),
                make("Set_Variable", assignment="inside = yes"),
            ]),
            make("Set_Variable", assignment="after = yes"),
        ]
        self.run_actions(actions)

        self.assertEqual(count("auto"), 2)
        self.assertEqual(self.variables["inside"], "yes")
        self.assertEqual(self.variables["after"], "yes")

    def test_top_level_retry_unchanged(self):
        actions = [
            make("Test_Nested_Marker", test_id="first"),
            make("Test_Nested_Flaky", test_id="top"),
            make("Set_Variable", assignment="after = yes"),
        ]
        with self.assertRaises(ActionError) as raised:
            self.run_actions(actions, track_recovery=True)

        error = raised.exception
        self.assertEqual(error.top_index, 1)
        self.assertEqual(error.pre_snapshot, {})
        self.assertEqual(error.failed_path, "1")
        self.assertEqual(count("first"), 1)

        resume_actions(error.retry_continuation)

        self.assertEqual(count("first"), 1)
        self.assertEqual(count("top"), 2)
        self.assertEqual(self.variables["after"], "yes")


if __name__ == "__main__":
    unittest.main()
