# -*- coding: utf-8 -*-
"""The project's on-run-end-success setting, restart budget and alerts."""

import unittest

from tests.support import REPO_ROOT
from isoxya.browser.config import normalize_project_config
from isoxya.runs.restart import restart_budget
from isoxya.runs.retry import RetryBudget
from isoxya.settings.success import (
    DEFAULT_SUCCESS_MAX_RESTARTS, DEFAULT_SUCCESS_RESTART_WINDOW,
    SUCCESS_END, SUCCESS_RESTART, normalize_notify_on_failure,
    normalize_notify_on_success, normalize_success_behavior,
    normalize_success_max_restarts, normalize_success_restart_window,
    notify_on_failure, notify_on_success, success_behavior,
    success_max_restarts, success_restart_window,
)


class SuccessSettingTest(unittest.TestCase):
    def test_known_tokens_are_kept(self):
        for token in (SUCCESS_END, SUCCESS_RESTART):
            self.assertEqual(normalize_success_behavior(token), token)

    def test_human_spellings_are_accepted(self):
        self.assertEqual(normalize_success_behavior("end run"), SUCCESS_END)
        self.assertEqual(
            normalize_success_behavior("Restart the run"), SUCCESS_RESTART)
        self.assertEqual(
            normalize_success_behavior("return to editing"), SUCCESS_END)

    def test_an_unknown_value_falls_back_to_ending(self):
        self.assertEqual(normalize_success_behavior("keep"), SUCCESS_END)
        self.assertIsNone(normalize_success_behavior("sometimes", None))

    def test_an_old_project_gets_end_and_quiet_alerts(self):
        config = normalize_project_config({"default_selector": "CSS Selector"})
        self.assertEqual(config["on_run_end_success"], SUCCESS_END)
        self.assertEqual(
            config["success_max_restarts"], DEFAULT_SUCCESS_MAX_RESTARTS)
        self.assertEqual(
            config["success_restart_window"], DEFAULT_SUCCESS_RESTART_WINDOW)
        self.assertFalse(config["notify_on_success"])
        self.assertFalse(config["notify_on_failure"])

    def test_restart_limits_are_normalized_in_the_project(self):
        config = normalize_project_config({
            "success_max_restarts": "3",
            "success_restart_window": "90",
        })
        self.assertEqual(config["success_max_restarts"], 3)
        self.assertEqual(config["success_restart_window"], 90)
        self.assertEqual(normalize_success_max_restarts(0), 0)
        self.assertEqual(
            success_max_restarts({"success_max_restarts": 0}), 0)
        for bad in (-1, 1.5, "101", True):
            self.assertEqual(
                normalize_success_max_restarts(bad),
                DEFAULT_SUCCESS_MAX_RESTARTS)
        for bad in (-1, 1.5, "86401", True):
            self.assertEqual(
                normalize_success_restart_window(bad),
                DEFAULT_SUCCESS_RESTART_WINDOW)
        self.assertEqual(success_max_restarts({}), 1)
        self.assertEqual(success_restart_window({}), 0)

    def test_alert_switches_are_read_forgivingly(self):
        self.assertTrue(normalize_notify_on_success("yes"))
        self.assertTrue(normalize_notify_on_failure("1"))
        self.assertFalse(normalize_notify_on_success("off"))
        self.assertFalse(normalize_notify_on_success(0))
        self.assertIsNone(normalize_notify_on_success("maybe", None))
        self.assertTrue(notify_on_success({"notify_on_success": True}))
        self.assertTrue(notify_on_failure({"notify_on_failure": "true"}))
        self.assertFalse(notify_on_success({}))
        self.assertFalse(notify_on_failure(None))

    def test_the_project_normalizer_canonicalizes_the_value(self):
        config = normalize_project_config({
            "on_run_end_success": "Restart run"})
        self.assertEqual(config["on_run_end_success"], SUCCESS_RESTART)
        config = normalize_project_config({
            "on_run_end_success": "nonsense"})
        self.assertEqual(config["on_run_end_success"], SUCCESS_END)
        self.assertEqual(success_behavior(None), SUCCESS_END)

    def test_the_restart_budget_reads_the_project(self):
        budget = restart_budget({
            "success_max_restarts": 4,
            "success_restart_window": 30,
        })
        self.assertEqual(budget.max_retries, 4)
        self.assertEqual(budget.window_seconds, 30)
        default = restart_budget(None)
        self.assertEqual(default.max_retries, 1)
        self.assertEqual(default.window_seconds, 0)


class RunSuccessMixinTest(unittest.TestCase):
    def _host(self, behavior=SUCCESS_END, restarts=1, window=0,
              test_run=False):
        from isoxya.ui.shell.run_success import RunSuccessMixin

        calls = []

        class Host(RunSuccessMixin):
            webdriver_config = {
                "on_run_end_success": behavior,
                "success_max_restarts": restarts,
                "success_restart_window": window,
            }
            _restart_budget = None
            _test_run_on_finish = object() if test_run else None

            def _exit_run_mode(self, message):
                calls.append(("end", message))

            def _begin_new_run(self, keep_restart_budget=False,
                               keep_retry_budget=False):
                calls.append(("restart", keep_restart_budget))

            def _finish_run_success(self, message):
                calls.append(("keep", message))

            def _stop_failed_run(self):
                calls.append("stop")

        return Host(), calls

    def test_end_leaves_run_mode(self):
        host, calls = self._host()
        self.assertFalse(host._apply_success_behavior("done"))
        self.assertEqual(calls, [("end", "done")])

    def test_restart_uses_the_budget_and_keeps_it(self):
        host, calls = self._host(SUCCESS_RESTART, restarts=2)
        self.assertTrue(host._apply_success_behavior("one"))
        self.assertTrue(host._apply_success_behavior("two"))
        self.assertFalse(host._apply_success_behavior("three"))
        self.assertEqual(calls, [
            ("restart", True), ("restart", True), ("end", "three")])

    def test_zero_restarts_means_unlimited(self):
        host, calls = self._host(SUCCESS_RESTART, restarts=0)
        for _ in range(50):
            self.assertTrue(host._apply_success_behavior("done"))
        self.assertEqual(calls, [("restart", True)] * 50)

    def test_the_restart_window_still_ends_the_budget(self):
        now = [100.0]
        host, calls = self._host(SUCCESS_RESTART, restarts=0, window=10)
        host._restart_budget = RetryBudget(0, 10, clock=lambda: now[0])
        self.assertTrue(host._apply_success_behavior("one"))
        now[0] = 110.0
        self.assertFalse(host._apply_success_behavior("two"))
        self.assertEqual(calls, [("restart", True), ("end", "two")])

    def test_an_ai_test_run_keeps_its_existing_success_state(self):
        host, calls = self._host(SUCCESS_RESTART, test_run=True)
        self.assertFalse(host._apply_success_behavior("done"))
        self.assertEqual(calls, [("keep", "done")])

    def test_a_quit_waits_instead_of_restarting(self):
        host, calls = self._host(SUCCESS_RESTART, restarts=5)
        host._stop_then = lambda: None
        self.assertFalse(host._apply_success_behavior("done"))
        self.assertEqual(calls, [("end", "done")])

    def test_a_failure_end_remembers_why(self):
        host, calls = self._host()
        host._end_failed_run("boom")
        self.assertEqual(calls, ["stop"])
        self.assertEqual(host._failure_end_message, "boom")

    def test_failure_alerts_are_read_from_the_project(self):
        host, _calls = self._host()
        self.assertFalse(host._failure_alert_enabled())
        host.webdriver_config = {"notify_on_failure": True}
        self.assertTrue(host._failure_alert_enabled())


class SuccessSurfaceTest(unittest.TestCase):
    def test_configure_exposes_the_success_controls(self):
        layout = (REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
                  "browser_profile" / "layout.py").read_text(encoding="utf-8")
        config = (REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
                  "browser_profile" / "config.py").read_text(encoding="utf-8")
        self.assertIn('"When a Run Succeeds"', layout)
        self.assertIn("SUCCESS_LABELS", layout)
        self.assertIn("self.success_expander", layout)
        self.assertIn('set_title("Maximum Restarts")', layout)
        self.assertIn('set_title("Restart Window (seconds)")', layout)
        self.assertIn('set_title("Notify on Success")', layout)
        self.assertIn('set_title("Notify on Failure")', layout)
        self.assertIn(
            'settings.append(("on_run_end_success", success))', config)
        self.assertIn(
            'settings.append(("success_max_restarts", str(restarts)))',
            config)
        self.assertIn(
            '("notify_on_success", self.notify_on_success_row,',
            config)
        self.assertIn("success_row.set_selected", config)

    def test_the_setting_is_in_the_project_defaults(self):
        from isoxya.settings.defaults import DEFAULT_PROJECT_CONFIG

        self.assertEqual(
            DEFAULT_PROJECT_CONFIG["on_run_end_success"], SUCCESS_END)
        self.assertEqual(
            DEFAULT_PROJECT_CONFIG["success_max_restarts"],
            DEFAULT_SUCCESS_MAX_RESTARTS)
        self.assertEqual(
            DEFAULT_PROJECT_CONFIG["success_restart_window"],
            DEFAULT_SUCCESS_RESTART_WINDOW)
        self.assertFalse(DEFAULT_PROJECT_CONFIG["notify_on_success"])
        self.assertFalse(DEFAULT_PROJECT_CONFIG["notify_on_failure"])

    def test_every_surface_knows_the_settings(self):
        from isoxya.command_engine.definitions import (
            PROJECT_SETTING_KEYS, PROJECT_SETTING_LABELS,
        )

        for key in ("on_run_end_success", "success_max_restarts",
                    "success_restart_window", "notify_on_success",
                    "notify_on_failure"):
            self.assertIn(key, PROJECT_SETTING_KEYS)
            self.assertIn(key, PROJECT_SETTING_LABELS)
        prompt = (REPO_ROOT / "isoxya" / "ai" / "agent" /
                  "default_prompts.py").read_text(encoding="utf-8")
        self.assertIn("on_run_end_success", prompt)
        self.assertIn("success_max_restarts", prompt)
        self.assertIn("notify_on_failure", prompt)

    def test_a_failure_end_keeps_the_old_stopped_notice_when_off(self):
        runner = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                  "runner.py").read_text(encoding="utf-8")
        self.assertIn("and self._failure_alert_enabled()", runner)
        self.assertIn("NOTICE_STOPPED, \"Stopped.\"", runner)

    def test_the_editor_uses_the_success_handler(self):
        runner = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                  "runner.py").read_text(encoding="utf-8")
        self.assertIn("restarted = self._apply_success_behavior(", runner)
        self.assertIn("if not restarted:", runner)

    def test_the_editor_starts_a_fresh_restart_budget_per_run(self):
        runner = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                  "runner.py").read_text(encoding="utf-8")
        begin = runner.index("def _begin_new_run(")
        begin_end = runner.index("\n    def ", begin + 1)
        block = runner[begin:begin_end]
        self.assertIn("keep_restart_budget", block)
        self.assertIn("self._restart_budget = restart_budget(", block)


if __name__ == "__main__":
    unittest.main()
