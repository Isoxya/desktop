# -*- coding: utf-8 -*-
"""Automatic retries, run metadata and run deadlines, without a browser."""

import queue
import time
import unittest

from webstudio.actions.registry import _REGISTERED, action, new_action
from webstudio.actions.retry import (
    RetryPolicy, is_idempotent, retry_policy, should_retry,
)
from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.actions.runtime.interpreter import execute_actions
from webstudio.actions.runtime.logging import snapshot_vars
from webstudio.actions.spec import ActionSpec


class FakeWindow:
    def __init__(self, run_timeout=0):
        self.webdriver_config = {"wait_timeout": 1, "run_timeout": run_timeout}
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False
        self.messages = []

    def check_pause_and_stop(self):
        return self.stop_requested

    def log_message(self, message):
        self.messages.append(message)


def make(name, **settings):
    item = new_action(name)
    item.update(settings)
    return item


def _register(name, run, idempotent=False):
    action(
        ActionSpec(name, "Test", "Retry test action",
                   idempotent=idempotent),
        run=run,
    )


def _flaky(ctx):
    attempts = ctx.runtime_vars.get("_flaky_attempts", 0) + 1
    ctx.runtime_vars["_flaky_attempts"] = attempts
    if attempts < 3:
        raise ActionError("temporary", code="timeout", retryable=True)
    ctx.runtime_vars["flaky_ok"] = True


def _always_fails(ctx):
    attempts = ctx.runtime_vars.get("_unsafe_attempts", 0) + 1
    ctx.runtime_vars["_unsafe_attempts"] = attempts
    raise ActionError("nope", code="timeout", retryable=True)


def _coded_failure(ctx):
    attempts = ctx.runtime_vars.get("_coded_attempts", 0) + 1
    ctx.runtime_vars["_coded_attempts"] = attempts
    raise ActionError(
        "coded", code=ctx.action.get("code", "timeout"), retryable=True)


def _record_meta(ctx):
    ctx.runtime_vars["seen_run_id"] = ctx.res("@run_id")
    ctx.runtime_vars["seen_attempt"] = ctx.res("@attempt")


class RetryPolicyTest(unittest.TestCase):
    def test_delay_grows_with_backoff_and_stops_at_the_cap(self):
        policy = RetryPolicy(attempts=3, delay=2, backoff=3, max_delay=10)
        self.assertEqual(policy.delay_for(1), 2)
        self.assertEqual(policy.delay_for(2), 6)
        self.assertEqual(policy.delay_for(3), 10)
        self.assertEqual(policy.delay_for(4), 10)

    def test_old_actions_get_safe_defaults(self):
        policy = retry_policy({})
        self.assertEqual(policy.attempts, 0)
        self.assertFalse(policy.unsafe)
        self.assertEqual(policy.codes, ())

    def test_idempotency_is_explicit_or_read_only(self):
        self.assertTrue(is_idempotent({"name": "Get_Page_Title"}))
        self.assertTrue(is_idempotent({"name": "Wait_For_Element"}))
        self.assertTrue(is_idempotent({"name": "API_Call", "method": "GET"}))
        self.assertFalse(is_idempotent({"name": "API_Call", "method": "POST"}))
        self.assertFalse(is_idempotent({"name": "Click_Element"}))

    def test_unsafe_actions_need_an_explicit_opt_in(self):
        error = ActionError("temporary", code="timeout", retryable=True)
        safe_policy = RetryPolicy(attempts=2)
        self.assertFalse(should_retry(
            safe_policy, error, {"name": "Click_Element"}, None, 1))
        unsafe_policy = retry_policy(
            {"retry_attempts": 2, "retry_unsafe": True})
        self.assertTrue(should_retry(
            unsafe_policy, error, {"name": "Click_Element"}, None, 1))

    def test_attempt_limit_counts_the_first_run(self):
        policy = RetryPolicy(attempts=2)
        error = ActionError("temporary", code="timeout", retryable=True)
        safe = {"name": "Get_Page_Title"}
        self.assertTrue(should_retry(policy, error, safe, None, 1))
        self.assertTrue(should_retry(policy, error, safe, None, 2))
        self.assertFalse(should_retry(policy, error, safe, None, 3))

    def test_explicit_code_filter_overrides_retryable(self):
        policy = RetryPolicy(attempts=1, codes=("connection_error",))
        error = ActionError("server", code="http_status", retryable=True)
        self.assertFalse(should_retry(
            policy, error, {"name": "Get_Page_Title"}, None, 1))
        policy = RetryPolicy(attempts=1, codes=("http_*",))
        self.assertTrue(should_retry(
            policy, error, {"name": "Get_Page_Title"}, None, 1))


class RetryInterpreterTest(unittest.TestCase):
    def setUp(self):
        self.window = FakeWindow()
        self.variables = {}
        _register("Test_Flaky", _flaky, idempotent=True)
        _register("Test_Unsafe", _always_fails)
        _register("Test_Coded", _coded_failure, idempotent=True)
        _register("Test_RecordMeta", _record_meta, idempotent=True)
        for name in ("Test_Flaky", "Test_Unsafe", "Test_Coded",
                     "Test_RecordMeta"):
            self.addCleanup(lambda n=name: _REGISTERED.pop(n, None))

    def run_actions(self, actions, **kwargs):
        return execute_actions(
            self.window, actions, self.variables, None, **kwargs)

    def test_idempotent_action_retries_until_it_succeeds(self):
        self.run_actions([
            make("Test_Flaky", retry_attempts=2, retry_delay=0),
        ])
        self.assertEqual(self.variables["_flaky_attempts"], 3)
        self.assertTrue(self.variables["flaky_ok"])

    def test_non_idempotent_action_runs_once_without_opt_in(self):
        with self.assertRaises(ActionError):
            self.run_actions([
                make("Test_Unsafe", retry_attempts=2, retry_delay=0),
            ])
        self.assertEqual(self.variables["_unsafe_attempts"], 1)

    def test_retry_unsafe_allows_the_retry(self):
        with self.assertRaises(ActionError):
            self.run_actions([
                make("Test_Unsafe", retry_attempts=1, retry_delay=0,
                     retry_unsafe=True),
            ])
        self.assertEqual(self.variables["_unsafe_attempts"], 2)

    def test_retry_on_filters_error_codes(self):
        with self.assertRaises(ActionError):
            self.run_actions([
                make("Test_Coded", code="http_status", retry_attempts=1,
                     retry_delay=0, retry_on="connection_error"),
            ])
        self.assertEqual(self.variables["_coded_attempts"], 1)

        self.variables = {}
        with self.assertRaises(ActionError):
            self.run_actions([
                make("Test_Coded", code="http_status", retry_attempts=1,
                     retry_delay=0, retry_on="http_*"),
            ])
        self.assertEqual(self.variables["_coded_attempts"], 2)

    def test_run_id_and_attempt_are_visible_but_do_not_leak(self):
        self.run_actions(
            [make("Test_RecordMeta")], run_id="run-123")
        self.assertEqual(self.variables["seen_run_id"], "run-123")
        self.assertEqual(self.variables["seen_attempt"], 1)
        self.assertNotIn("run_id", self.variables)
        self.assertNotIn("attempt", self.variables)
        snapshot = snapshot_vars(self.variables)
        self.assertNotIn("run_id", snapshot)
        self.assertNotIn("attempt", snapshot)

    def test_a_past_run_deadline_fails_before_the_next_action(self):
        with self.assertRaises(ActionError) as raised:
            self.run_actions(
                [make("Test_RecordMeta")],
                run_deadline=time.monotonic() - 1)
        self.assertEqual(raised.exception.code, "run_timeout")
        self.assertNotIn("seen_run_id", self.variables)

    def test_configured_run_timeout_sets_a_deadline(self):
        from unittest import mock

        window = FakeWindow(run_timeout=1)
        moments = iter([100.0, 200.0])

        def fake_monotonic():
            return next(moments, 200.0)

        variables = {}
        with mock.patch(
                "webstudio.actions.runtime.interpreter.time.monotonic",
                new=fake_monotonic):
            with self.assertRaises(ActionError) as raised:
                execute_actions(
                    window, [make("Test_RecordMeta")], variables, None)
        self.assertEqual(raised.exception.code, "run_timeout")
        self.assertNotIn("seen_run_id", variables)


if __name__ == "__main__":
    unittest.main()
