# -*- coding: utf-8 -*-
"""The one-line status a project card shows for its run."""

import unittest

from webstudio.app.events import (
    ActionStarted, RunFailed, RunFinished, UserPrompt,
)
from webstudio.runs.session import RunSession
from webstudio.runs.status import (
    KIND_ATTENTION, KIND_FAILED, KIND_PAUSED, KIND_PROMPT, KIND_RUNNING,
    KIND_STARTING, KIND_STOPPED, KIND_STOPPING, KIND_SUCCESS, describe,
    format_elapsed,
)
from tests.test_run_session import FakeHeadless


def make(**kwargs):
    return RunSession("/p/a.webstudio", "a", [{"name": "Go"}], {}, {},
                      headless_factory=FakeHeadless, **kwargs)


def started(now=100.0):
    run = make()
    run.prepare()
    run.started_at = 100.0
    return run


class ElapsedTest(unittest.TestCase):
    def test_short_and_long_times(self):
        self.assertEqual(format_elapsed(0), "0:00")
        self.assertEqual(format_elapsed(7.9), "0:07")
        self.assertEqual(format_elapsed(65), "1:05")
        self.assertEqual(format_elapsed(3725), "1:02:05")
        self.assertEqual(format_elapsed(-4), "0:00")


class DescribeTest(unittest.TestCase):
    def test_a_run_that_has_not_started_says_so(self):
        run = make()
        run.prepare()
        status = describe(run, now=0)
        self.assertEqual(status.kind, KIND_STARTING)
        self.assertTrue(status.spinning)
        self.assertTrue(status.can_stop)
        self.assertFalse(status.can_pause)

    def test_a_working_run_names_its_action_and_time(self):
        run = started()
        run.apply(ActionStarted(index=0, action={"name": "Click Link"}))
        status = describe(run, now=142.0)
        self.assertEqual(status.kind, KIND_RUNNING)
        self.assertEqual(status.text, "Running · Click Link · 0:42")
        self.assertTrue(status.spinning)
        self.assertTrue(status.can_pause and status.can_stop)
        self.assertFalse(status.can_recover)

    def test_without_an_action_only_the_time_shows(self):
        self.assertEqual(describe(started(), now=103).text, "Running · 0:03")

    def test_a_paused_run_offers_to_resume(self):
        run = started()
        run.toggle_pause()
        status = describe(run, now=110)
        self.assertEqual(status.kind, KIND_PAUSED)
        self.assertTrue(status.paused and status.can_pause)
        self.assertFalse(status.spinning)
        self.assertEqual(status.text, "Paused · 0:10")

    def test_a_stopping_run_cannot_be_stopped_again(self):
        run = started()
        run.request_stop()
        status = describe(run, now=110)
        self.assertEqual(status.kind, KIND_STOPPING)
        self.assertFalse(status.can_stop)
        self.assertFalse(status.can_pause)

    def test_a_failed_run_waiting_for_a_decision_offers_retry_and_skip(self):
        run = started()
        run.apply(RunFailed(
            message="Execution failed: no such element\nmore detail",
            failed_index=0, snapshot={"a": 1}))
        run.in_progress = False
        status = describe(run, now=110)
        self.assertEqual(status.kind, KIND_ATTENTION)
        self.assertEqual(status.text, "Failed · Execution failed: no such element")
        self.assertTrue(status.can_recover and status.can_stop)
        self.assertEqual(status.style, "warning")
        self.assertFalse(status.spinning)

    def test_a_run_with_a_time_limit_counts_down(self):
        run = make()
        run.config = {"failure_wait": 90}
        run.prepare()
        run.started_at = 100.0
        run.apply(RunFailed(message="boom", failed_index=0, snapshot={}))
        run.in_progress = False
        run.waiting_since = 1000.0
        status = describe(run, now=1030.0)
        self.assertEqual(status.kind, KIND_ATTENTION)
        self.assertEqual(status.text, "Failed · boom · ends in 1:00")
        self.assertEqual(
            describe(run, now=1089.2).text, "Failed · boom · ends in 0:01")

    def test_a_run_without_a_limit_does_not_count_down(self):
        run = started()
        run.apply(RunFailed(message="boom", failed_index=0, snapshot={}))
        run.in_progress = False
        self.assertEqual(describe(run, now=500).text, "Failed · boom")

    def test_a_long_reason_is_cut_short(self):
        run = started()
        run.apply(RunFailed(message="x" * 400, failed_index=0, snapshot={}))
        run.in_progress = False
        self.assertLessEqual(len(describe(run, now=110).text), 150)
        self.assertTrue(describe(run, now=110).text.endswith("…"))

    def test_a_question_comes_before_everything_else(self):
        run = started()
        run.apply(UserPrompt(title="t", message="m", callback=print))
        status = describe(run, now=110)
        self.assertEqual(status.kind, KIND_PROMPT)
        self.assertTrue(status.can_answer and status.can_stop)

    def test_results_are_final(self):
        run = started()
        run.apply(RunFinished("ok", status="success"))
        status = describe(run, now=10**6)
        self.assertEqual(status.kind, KIND_SUCCESS)
        self.assertTrue(status.finished)
        self.assertEqual(status.icon, "object-select-symbolic")
        self.assertFalse(status.can_stop or status.can_pause)

        run = started()
        run.apply(RunFinished("stopped", stopped=True, status="stopped"))
        self.assertEqual(describe(run, now=105).kind, KIND_STOPPED)

        run = started()
        run.apply(RunFinished(
            "Execution failed: boom", status="failed",
            error=RuntimeError("boom")))
        status = describe(run, now=105)
        self.assertEqual(status.kind, KIND_FAILED)
        self.assertEqual(status.text, "Failed · Execution failed: boom")
        self.assertEqual(status.style, "error")
        self.assertTrue(status.finished)

    def test_the_finished_time_does_not_keep_growing(self):
        run = started()
        run.apply(RunFinished("ok", status="success"))
        run.finished_at = 130.0
        self.assertEqual(describe(run, now=500).text, "Finished · 0:30")


if __name__ == "__main__":
    unittest.main()
