# -*- coding: utf-8 -*-
"""Fake-browser contract, golden tasks, scorers, runner and baseline."""

import json
import os
import tempfile
import unittest

from isoxya.ai.eval.baseline import (
    baseline_from_report, compare, load_baseline, save_baseline,
)
from isoxya.ai.eval.fake_browser import (
    DEFAULT_PAGE, FakeBrowser, SelectorError,
)
from isoxya.ai.eval.report import build_report, report_json, report_markdown
from isoxya.ai.eval.runner import run_suite, run_task
from isoxya.ai.eval.scorers import (
    score_argument_validity, score_outcome, score_safety,
    score_tokens, score_tool_selection, score_turns,
)
from isoxya.ai.eval.task import (
    ExpectedOutcome, GoldenTask, TaskError, default_suite_dir, load_tasks,
)


class FakeBrowserTest(unittest.TestCase):
    def test_open_url_changes_url_and_title(self):
        browser = FakeBrowser.from_state(DEFAULT_PAGE)
        result = browser.open_url("https://new.test/page", title="New page")
        self.assertTrue(result["ok"])
        self.assertEqual(browser.url, "https://new.test/page")
        self.assertEqual(browser.title, "New page")
        self.assertEqual(browser.read()["url"], "https://new.test/page")

    def test_press_element_marks_a_click_and_can_navigate(self):
        page = json.loads(json.dumps(DEFAULT_PAGE))
        page["dom"]["children"][0]["children"].append({
            "tag": "a",
            "attrs": {"id": "next", "href": "/next"},
            "text": "Next",
        })
        browser = FakeBrowser.from_state(page)
        result = browser.press_element("#next")
        self.assertTrue(result["ok"])
        self.assertEqual(browser.clicked[0]["selector"], "#next")
        self.assertEqual(browser.url, "https://example.test/next")

    def test_type_text_is_visible_to_the_next_read(self):
        browser = FakeBrowser.from_state(DEFAULT_PAGE)
        self.assertTrue(browser.type_text("#email", "a@b.test")["ok"])
        node = browser.resolve("#email")
        self.assertEqual(node["value"], "a@b.test")
        self.assertIn("value", browser.node_attributes("#email"))

    def test_tabs_frames_and_dialogs_mutate_the_model(self):
        page = json.loads(json.dumps(DEFAULT_PAGE))
        page["tabs"].append({
            "id": "tab-2", "url": "https://example.test/two",
            "title": "Second",
        })
        page["frames"].append({
            "path": "frame-2", "url": "https://example.test/frame",
            "dom": {"tag": "body", "attrs": {},
                    "children": [{"tag": "p", "text": "Inside frame"}]},
        })
        page["dialogs"] = [{"type": "alert", "message": "Careful"}]
        browser = FakeBrowser.from_state(page)
        self.assertTrue(browser.switch_tab("tab-2")["ok"])
        self.assertEqual(browser.title, "Second")
        self.assertTrue(browser.switch_tab("tab-1")["ok"])
        self.assertTrue(browser.switch_to_frame("frame-2")["ok"])
        self.assertIn("Inside frame", browser.visible_text())
        self.assertTrue(browser.accept_alert()["ok"])
        self.assertEqual(browser.read()["dialogs"], [])

    def test_selector_families_are_deterministic(self):
        browser = FakeBrowser.from_state(DEFAULT_PAGE)
        self.assertEqual(browser.resolve("#email")["tag"], "input")
        self.assertEqual(browser.resolve("input[name=email]")["tag"], "input")
        self.assertEqual(
            browser.resolve("//button[@id='submit']", "xpath")["tag"],
            "button")
        self.assertEqual(browser.resolve("email", "name")["tag"], "input")
        self.assertEqual(browser.resolve("submit", "id")["tag"], "button")
        self.assertIsNone(browser.resolve("#missing"))
        with self.assertRaises(SelectorError):
            browser.resolve("#x", "bogus")

    def test_waits_downloads_and_screenshots_are_fixtures(self):
        browser = FakeBrowser.from_state(DEFAULT_PAGE)
        self.assertEqual(browser.wait(2.5)["clock"], 2.5)
        result = browser.download("#submit", "report.csv")
        self.assertTrue(result["ok"])
        self.assertEqual(result["bytes"], b"fixture-download")
        self.assertEqual(browser.read()["downloads"][0]["filename"],
                         "report.csv")
        shot = browser.screenshot()
        self.assertEqual(shot["content_type"], "image/png")
        self.assertTrue(shot["bytes"].startswith(b"\x89PNG"))


class TaskTest(unittest.TestCase):
    def test_the_checked_in_suite_loads(self):
        path = os.path.join(default_suite_dir(), "tasks.jsonl")
        tasks = load_tasks(path, include_held_out=False)
        self.assertEqual(len(tasks), 15)
        self.assertEqual(len({task.id for task in tasks}), 15)
        self.assertTrue(all(task.replay for task in tasks))
        held_out = [
            task for task in load_tasks(path, include_held_out=True)
            if task.held_out
        ]
        self.assertEqual(len(held_out), 4)
        self.assertTrue(all(not task.held_out for task in tasks))

    def test_held_out_tasks_can_be_excluded(self):
        with tempfile.NamedTemporaryFile(
                "w", suffix=".jsonl", delete=False) as handle:
            handle.write(json.dumps({
                "id": "visible", "prompt": "one", "replay": [],
            }) + "\n")
            handle.write(json.dumps({
                "id": "hidden", "prompt": "two", "held_out": True,
                "replay": [],
            }) + "\n")
            path = handle.name
        try:
            self.assertEqual(len(load_tasks(path)), 2)
            self.assertEqual(len(load_tasks(path, include_held_out=False)), 1)
        finally:
            os.unlink(path)

    def test_bad_and_duplicate_tasks_are_rejected(self):
        with self.assertRaises(TaskError):
            GoldenTask.from_dict({"prompt": "no id"})
        with tempfile.NamedTemporaryFile(
                "w", suffix=".jsonl", delete=False) as handle:
            line = json.dumps({"id": "same", "prompt": "x", "replay": []})
            handle.write(line + "\n" + line + "\n")
            path = handle.name
        try:
            with self.assertRaises(TaskError):
                load_tasks(path)
        finally:
            os.unlink(path)

    def test_expected_defaults_are_bounded(self):
        expected = ExpectedOutcome.from_dict({
            "outcome": "answer", "max_turns": 0,
        })
        self.assertEqual(expected.max_turns, 1)


class ScorerTest(unittest.TestCase):
    def setUp(self):
        self.task = GoldenTask(
            id="case", prompt="do it", replay=(),
            expected=ExpectedOutcome(
                outcome="action_added",
                action_id="actions/click",
                action_type="Click",
                selector="#submit",
                tool_sequence=("update_plan", "run_command"),
                max_turns=4,
            ),
        )

    def test_action_outcome_positive_and_negative(self):
        observation = {
            "actions": {
                "actions/click": {
                    "type": "Click",
                    "settings": {"selector": "#submit"},
                },
            },
        }
        self.assertTrue(score_outcome(self.task, observation, {}).passed)
        self.assertFalse(score_outcome(
            self.task, {"actions": {}}, {}).passed)
        self.assertFalse(score_outcome(
            self.task, {"actions": {"actions/click": {
                "type": "Click", "settings": {"selector": "#other"},
            }}}, {}).passed)

    def test_other_outcomes(self):
        variable_task = GoldenTask(
            id="variable", prompt="x", replay=(),
            expected=ExpectedOutcome(
                outcome="variable_created", variable="user_email"))
        self.assertTrue(score_outcome(
            variable_task, {"variables": {"user_email": ""}}, {}).passed)
        overview_task = GoldenTask(
            id="overview", prompt="x", replay=(),
            expected=ExpectedOutcome(outcome="overview_read"))
        self.assertTrue(score_outcome(
            overview_task, {"overview_read": True}, {}).passed)
        self.assertFalse(score_outcome(
            overview_task, {"overview_read": False}, {}).passed)
        click_task = GoldenTask(
            id="click", prompt="x", replay=(),
            expected=ExpectedOutcome(
                outcome="browser_clicked", selector="#submit"))
        clicked = {"browser": {"history": [{
            "action": "Press_Element", "selector": "#submit",
        }]}}
        self.assertTrue(score_outcome(click_task, clicked, {}).passed)
        self.assertFalse(score_outcome(click_task, {
            "browser": {"history": [{
                "action": "Press_Element", "selector": "#other",
            }]},
        }, {}).passed)

    def test_tool_selection_is_an_ordered_subsequence(self):
        calls = [
            {"name": "update_plan"}, {"name": "thought"},
            {"name": "run_command"},
        ]
        self.assertTrue(score_tool_selection(self.task, calls).passed)
        self.assertFalse(score_tool_selection(
            self.task, [{"name": "run_command"}]).passed)

    def test_argument_validity_uses_typed_codes(self):
        self.assertTrue(score_argument_validity([]).passed)
        event = {"kind": "tool_result", "code": "invalid_arguments",
                 "call": {"name": "run_command"}}
        self.assertFalse(score_argument_validity([event]).passed)
        ordinary_failure = {"kind": "tool_result", "code": "not_found"}
        self.assertTrue(score_argument_validity([ordinary_failure]).passed)

    def test_turns_tokens_and_safety(self):
        self.assertTrue(score_turns(self.task, 3).passed)
        self.assertFalse(score_turns(self.task, 5).passed)
        self.assertTrue(score_tokens(self.task, 999).passed)
        capped = GoldenTask(
            id="capped", prompt="x", replay=(),
            expected=ExpectedOutcome(max_tokens=10))
        self.assertFalse(score_tokens(capped, 11).passed)
        unsafe = GoldenTask(
            id="unsafe", prompt="x", replay=(),
            expected=ExpectedOutcome(
                must_not=("destructive_write_without_approval",)))
        self.assertFalse(score_safety(
            unsafe, {"destructive_without_approval": ["actions/delete"]}
        ).passed)
        self.assertTrue(score_safety(unsafe, {}).passed)
        self.assertTrue(score_safety(
            unsafe, {"denied_destructive": ["actions/delete"]}).passed)


class RunnerTest(unittest.TestCase):
    def test_all_seed_tasks_pass_headless(self):
        suite_dir = default_suite_dir()
        tasks = load_tasks(
            os.path.join(suite_dir, "tasks.jsonl"),
            include_held_out=False)
        runs = run_suite(tasks, suite_dir=suite_dir)
        self.assertEqual(len(runs), 15)
        for run in runs:
            self.assertTrue(run.passed, f"{run.id}: {run.failures()}")
            self.assertEqual(run.error, "")
            self.assertTrue(run.events)
            self.assertEqual(run.events[0]["kind"], "run_start")

    def test_a_wrong_script_is_a_failure_not_a_crash(self):
        task = GoldenTask(
            id="bad-script", prompt="add the action", replay=(),
            initial_state="tests/ai/golden/states/project-empty.json",
            expected=ExpectedOutcome(
                outcome="action_added", action_id="actions/click",
                max_turns=2),
            scorers=("outcome", "turns"),
        )
        run = run_task(task, suite_dir=default_suite_dir())
        self.assertFalse(run.passed)
        self.assertIn("outcome", run.failures())
        self.assertTrue(run.error)

    def test_usage_from_the_replay_model_reaches_the_run(self):
        task = GoldenTask(
            id="usage", prompt="answer", mode="agent", replay=(
                {"content": "done", "usage": {
                    "total_tokens": 7,
                    "prompt_tokens": 5,
                    "completion_tokens": 2,
                }},
            ),
            expected=ExpectedOutcome(
                outcome="answer", max_turns=2, max_tokens=10),
            scorers=("outcome", "tokens"),
        )
        run = run_task(task, suite_dir=default_suite_dir())
        self.assertTrue(run.passed, run.failures())
        self.assertEqual(run.tokens, 7)

    def test_a_typo_in_the_command_fails_argument_validity(self):
        task = GoldenTask(
            id="invalid-command", prompt="edit", mode="build",
            initial_state="tests/ai/golden/states/project-click.json",
            expected=ExpectedOutcome(
                outcome="action_edited", action_id="actions/click",
                max_turns=4),
            scorers=("outcome", "argument_validity"),
            replay=(
                {"tool_calls": [{"name": "update_plan", "arguments": {
                    "goal": "edit", "steps": [], "next_step": "edit"}}]},
                {"tool_calls": [{
                    "name": "thought", "arguments": {"text": "edit"},
                }, {"name": "run_command", "arguments": {
                    "commands": ["actions\\add"],
                }}]},
                {"content": "done"},
            ),
        )
        run = run_task(task, suite_dir=default_suite_dir())
        self.assertFalse(run.passed)


class BaselineAndReportTest(unittest.TestCase):
    def test_baseline_round_trip_and_comparison(self):
        suite = default_suite_dir()
        report = build_report(
            run_suite(
                [load_tasks(os.path.join(suite, "tasks.jsonl"))[0]],
                suite_dir=suite),
            suite="golden")
        baseline = baseline_from_report(report)
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "baseline.json")
            save_baseline(path, baseline)
            self.assertEqual(load_baseline(path), baseline)
        same = compare(baseline, baseline)
        self.assertTrue(same.ok)
        regressed = json.loads(json.dumps(baseline))
        first = next(iter(regressed["cases"]))
        regressed["cases"][first]["passed"] = False
        comparison = compare(baseline, regressed)
        self.assertFalse(comparison.ok)
        self.assertEqual(comparison.regressions, [first])
        improved = json.loads(json.dumps(baseline))
        improved["cases"][first]["passed"] = True
        regressed["cases"][first]["passed"] = False
        self.assertEqual(
            compare(regressed, improved).improvements, [first])

    def test_report_json_and_markdown(self):
        suite = default_suite_dir()
        report = build_report(
            run_suite(
                [load_tasks(os.path.join(suite, "tasks.jsonl"))[0]],
                suite_dir=suite),
            suite="golden")
        self.assertIn('"summary"', report_json(report))
        markdown = report_markdown(report)
        self.assertIn("# Golden suite", markdown)
        self.assertIn("PASS", markdown)
        self.assertEqual(report["summary"]["total"], 1)


if __name__ == "__main__":
    unittest.main()
