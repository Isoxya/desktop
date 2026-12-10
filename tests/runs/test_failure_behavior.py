# -*- coding: utf-8 -*-
"""The project's on-run-end-fail setting and both run surfaces."""

import unittest
from types import SimpleNamespace

from tests.support import REPO_ROOT, require_gtk
from isoxya.browser.config import normalize_project_config
from isoxya.runs.retry import RetryBudget, retry_budget
from isoxya.settings.failure import (
    DEFAULT_FAILURE_MAX_RETRIES, DEFAULT_FAILURE_RETRY_WINDOW,
    FAILURE_ASK, FAILURE_DESCRIPTIONS, FAILURE_END, FAILURE_RETRY,
    FAILURE_SKIP, failure_behavior, failure_max_retries,
    failure_retry_window, normalize_failure_behavior,
    normalize_failure_max_retries, normalize_failure_retry_window,
)


class FailureSettingTest(unittest.TestCase):
    def test_known_tokens_are_kept(self):
        for token in (FAILURE_ASK, FAILURE_END, FAILURE_SKIP, FAILURE_RETRY):
            self.assertEqual(normalize_failure_behavior(token), token)

    def test_human_spellings_are_accepted(self):
        self.assertEqual(normalize_failure_behavior("End the run"), FAILURE_END)
        self.assertEqual(normalize_failure_behavior("skip action"), FAILURE_SKIP)
        self.assertEqual(normalize_failure_behavior("retry run"), FAILURE_RETRY)
        self.assertEqual(
            normalize_failure_behavior("restart the run"), FAILURE_RETRY)
        self.assertEqual(
            normalize_failure_behavior("Current behavior"), FAILURE_ASK)

    def test_an_unknown_value_falls_back_to_asking(self):
        self.assertEqual(normalize_failure_behavior("sometimes"), FAILURE_ASK)
        self.assertIsNone(normalize_failure_behavior("sometimes", None))

    def test_an_old_project_gets_the_current_behavior(self):
        config = normalize_project_config({"default_selector": "CSS Selector"})
        self.assertEqual(config["on_run_end_fail"], FAILURE_ASK)
        self.assertEqual(
            config["failure_max_retries"], DEFAULT_FAILURE_MAX_RETRIES)
        self.assertEqual(
            config["failure_retry_window"], DEFAULT_FAILURE_RETRY_WINDOW)

    def test_retry_limits_are_normalized_in_the_project(self):
        config = normalize_project_config({
            "failure_max_retries": "3",
            "failure_retry_window": "90",
        })
        self.assertEqual(config["failure_max_retries"], 3)
        self.assertEqual(config["failure_retry_window"], 90)
        self.assertEqual(normalize_failure_max_retries(0), 0)
        self.assertEqual(
            failure_max_retries({"failure_max_retries": 0}), 0)
        for bad in (-1, 1.5, "101", True):
            self.assertEqual(
                normalize_failure_max_retries(bad), DEFAULT_FAILURE_MAX_RETRIES)
        for bad in (-1, 1.5, "86401", True):
            self.assertEqual(
                normalize_failure_retry_window(bad),
                DEFAULT_FAILURE_RETRY_WINDOW)
        self.assertEqual(failure_max_retries({}), 1)
        self.assertEqual(failure_retry_window({}), 0)

    def test_the_project_normalizer_canonicalizes_the_value(self):
        config = normalize_project_config({"on_run_end_fail": "Skip action"})
        self.assertEqual(config["on_run_end_fail"], FAILURE_SKIP)
        config = normalize_project_config({"on_run_end_fail": "nonsense"})
        self.assertEqual(config["on_run_end_fail"], FAILURE_ASK)

    def test_reading_a_config_is_forgiving(self):
        self.assertEqual(
            failure_behavior({"on_run_end_fail": "Retry the run"}),
            FAILURE_RETRY)
        self.assertEqual(failure_behavior(None), FAILURE_ASK)


class FailureWaitTest(unittest.TestCase):
    def test_whole_seconds_are_kept(self):
        from isoxya.settings.failure import normalize_failure_wait

        self.assertEqual(normalize_failure_wait(0), 0)
        self.assertEqual(normalize_failure_wait("45"), 45)
        self.assertEqual(normalize_failure_wait(" 60 "), 60)
        self.assertEqual(normalize_failure_wait(30.0), 30)
        self.assertEqual(normalize_failure_wait(86400), 86400)

    def test_anything_else_falls_back(self):
        from isoxya.settings.failure import normalize_failure_wait

        for bad in (None, "", "soon", -1, "-5", 1.5, "2.5", 86401, True,
                    float("inf"), float("nan"), [], {}):
            self.assertEqual(normalize_failure_wait(bad), 0, repr(bad))
            self.assertIsNone(normalize_failure_wait(bad, None), repr(bad))

    def test_a_config_is_read_forgivingly(self):
        from isoxya.settings.failure import failure_wait

        self.assertEqual(failure_wait({"failure_wait": 12}), 12)
        self.assertEqual(failure_wait({}), 0)
        self.assertEqual(failure_wait(None), 0)
        self.assertEqual(failure_wait({"failure_wait": "x"}), 0)

    def test_a_new_project_waits_for_ever(self):
        from isoxya.settings.defaults import DEFAULT_PROJECT_CONFIG

        self.assertEqual(DEFAULT_PROJECT_CONFIG["failure_wait"], 0)

    def test_the_project_normalizer_cleans_it(self):
        self.assertEqual(
            normalize_project_config({"failure_wait": "30"})["failure_wait"],
            30)
        self.assertEqual(
            normalize_project_config({"failure_wait": "x"})["failure_wait"], 0)
        self.assertEqual(normalize_project_config({})["failure_wait"], 0)

    def test_it_belongs_to_the_project_not_the_installation(self):
        from isoxya.settings.defaults import DEFAULT_PROJECT_CONFIG

        self.assertIn("failure_wait", DEFAULT_PROJECT_CONFIG)

    def test_every_surface_knows_the_setting(self):
        from isoxya.command_engine.definitions import (
            PROJECT_SETTING_KEYS, PROJECT_SETTING_LABELS,
        )

        self.assertIn("failure_wait", PROJECT_SETTING_KEYS)
        self.assertEqual(PROJECT_SETTING_LABELS["failure_wait"],
                         "Wait for a decision")
        prompt = (REPO_ROOT / "isoxya" / "ai" / "agent" /
                  "default_prompts.py").read_text(encoding="utf-8")
        self.assertIn("failure_wait", prompt)


class EditorFailureBehaviorTest(unittest.TestCase):
    def _host(self, behavior, retries=1, window=0, test_run=False):
        from isoxya.ui.shell.runner import WindowRunnerMixin

        calls = []

        class Host(WindowRunnerMixin):
            webdriver_config = {
                "on_run_end_fail": behavior,
                "failure_max_retries": retries,
                "failure_retry_window": window,
            }
            _retry_budget = None
            _test_run_on_finish = object() if test_run else None

            def _stop_failed_run(self):
                calls.append("end")

            def _begin_new_run(self, keep_restart_budget=False,
                               keep_retry_budget=False):
                calls.append(("restart", keep_retry_budget))

            def on_skip_failed_clicked(self, _button=None):
                calls.append("skip")

            def on_retry_failed_clicked(self, _button=None):
                calls.append("retry")

        host = Host()
        return host, calls

    def _event(self, timed_out=False):
        error = SimpleNamespace(code="run_timeout") if timed_out else None
        return SimpleNamespace(
            failed_index=1, snapshot={"x": 1}, error=error)

    def test_ask_leaves_the_recovery_buttons(self):
        host, calls = self._host(FAILURE_ASK)
        self.assertFalse(host._apply_failure_behavior(self._event()))
        self.assertEqual(calls, [])

    def test_end_stops_the_run(self):
        host, calls = self._host(FAILURE_END)
        self.assertTrue(host._apply_failure_behavior(self._event()))
        self.assertEqual(calls, ["end"])

    def test_skip_uses_the_skip_handler(self):
        host, calls = self._host(FAILURE_SKIP)
        self.assertTrue(host._apply_failure_behavior(self._event()))
        self.assertEqual(calls, ["skip"])

    def test_retry_restarts_the_run_once_by_default_then_ends(self):
        host, calls = self._host(FAILURE_RETRY)
        self.assertTrue(host._apply_failure_behavior(self._event()))
        self.assertEqual(calls, [("restart", True)])
        # A second failure in the same run exhausts the default budget and
        # ends rather than leaving the run paused.
        self.assertTrue(host._apply_failure_behavior(self._event()))
        self.assertEqual(calls, [("restart", True), "end"])

    def test_a_configured_retry_count_is_honoured(self):
        host, calls = self._host(FAILURE_RETRY, retries=3)
        for _ in range(3):
            self.assertTrue(host._apply_failure_behavior(self._event()))
        self.assertTrue(host._apply_failure_behavior(self._event()))
        self.assertEqual(calls, [
            ("restart", True), ("restart", True), ("restart", True), "end"])

    def test_zero_retries_means_unlimited(self):
        host, calls = self._host(FAILURE_RETRY, retries=0)
        for _ in range(50):
            self.assertTrue(host._apply_failure_behavior(self._event()))
        self.assertEqual(calls, [("restart", True)] * 50)

    def test_zero_retries_still_obeys_the_window(self):
        now = [100.0]
        host, calls = self._host(FAILURE_RETRY, retries=0, window=10)
        host._retry_budget = RetryBudget(
            0, 10, clock=lambda: now[0])
        self.assertTrue(host._apply_failure_behavior(self._event()))
        now[0] = 110.0
        self.assertTrue(host._apply_failure_behavior(self._event()))
        self.assertEqual(calls, [("restart", True), "end"])

    def test_the_retry_window_ends_after_the_deadline(self):
        now = [100.0]
        host, calls = self._host(FAILURE_RETRY, retries=5, window=10)
        host._retry_budget = RetryBudget(
            5, 10, clock=lambda: now[0])
        self.assertTrue(host._apply_failure_behavior(self._event()))
        now[0] = 110.0
        self.assertTrue(host._apply_failure_behavior(self._event()))
        self.assertEqual(calls, [("restart", True), "end"])

    def test_a_new_run_gets_a_fresh_budget(self):
        host, _calls = self._host(FAILURE_RETRY, retries=3)
        first = retry_budget(host.webdriver_config)
        first.consume()
        second = retry_budget(host.webdriver_config)
        self.assertEqual(second.used, 0)
        self.assertIsNot(first, second)
        runner = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                  "runner.py").read_text(encoding="utf-8")
        begin = runner.index("def _begin_new_run(")
        begin_end = runner.index("\n    def ", begin + 1)
        begin_block = runner[begin:begin_end]
        self.assertIn(
            "self._retry_budget = retry_budget(", begin_block)
        self.assertIn("if not keep_retry_budget:", begin_block)
        recovery = runner.index("def _start_recovery(")
        recovery_end = runner.index("\n    def ", recovery + 1)
        self.assertNotIn("_retry_budget", runner[recovery:recovery_end])
        success = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                   "run_success.py").read_text(encoding="utf-8")
        self.assertIn("keep_retry_budget=True", success)

    def test_a_timeout_ends_instead_of_retrying(self):
        host, calls = self._host(FAILURE_RETRY)
        self.assertTrue(
            host._apply_failure_behavior(self._event(timed_out=True)))
        self.assertEqual(calls, ["end"])

    def test_an_ai_test_run_reports_the_failure_instead(self):
        host, calls = self._host(FAILURE_RETRY, test_run=True)
        self.assertFalse(host._apply_failure_behavior(self._event()))
        self.assertEqual(calls, [])


class RunSuccessMixinFailureTest(unittest.TestCase):
    def _host(self, retries=1, window=0):
        from isoxya.ui.shell.run_success import RunSuccessMixin

        calls = []

        class Host(RunSuccessMixin):
            webdriver_config = {
                "on_run_end_fail": FAILURE_RETRY,
                "failure_max_retries": retries,
                "failure_retry_window": window,
            }
            _retry_budget = None
            _failure_end_message = ""

            def _begin_new_run(self, keep_restart_budget=False,
                               keep_retry_budget=False):
                calls.append((
                    "restart", keep_restart_budget, keep_retry_budget))

            def _stop_failed_run(self):
                calls.append(("end", self._failure_end_message))

        return Host(), calls

    def test_retry_restarts_the_run_and_keeps_its_budget(self):
        host, calls = self._host(retries=2)
        self.assertTrue(host._restart_failed_run("boom"))
        self.assertTrue(host._restart_failed_run("boom"))
        self.assertFalse(host._restart_failed_run("boom"))
        self.assertEqual(calls, [
            ("restart", False, True), ("restart", False, True),
            ("end", "boom")])


class FailureSettingSurfaceTest(unittest.TestCase):
    def test_configure_exposes_the_combo(self):
        layout = (REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
                  "browser_profile" / "layout.py").read_text(encoding="utf-8")
        config = (REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
                  "browser_profile" / "config.py").read_text(encoding="utf-8")
        self.assertIn('"When a Run Fails"', layout)
        self.assertIn("FAILURE_LABELS", layout)
        self.assertIn("self.failure_expander", layout)
        self.assertIn('set_title("Maximum Retries")', layout)
        self.assertIn('set_title("Retry Window (seconds)")', layout)
        self.assertIn('settings.append(("on_run_end_fail", failure))', config)
        self.assertIn(
            'settings.append(("failure_max_retries", str(retries)))', config)
        self.assertIn(
            'settings.append(("failure_retry_window", str(window)))', config)
        self.assertIn("self.failure_row.set_selected", config)

    def test_the_setting_is_in_the_project_defaults(self):
        from isoxya.settings.defaults import DEFAULT_PROJECT_CONFIG

        self.assertEqual(DEFAULT_PROJECT_CONFIG["on_run_end_fail"], FAILURE_ASK)
        self.assertIn(
            "retry count or retry time limit",
            FAILURE_DESCRIPTIONS[FAILURE_RETRY])
        self.assertIn(
            "0 means unlimited", FAILURE_DESCRIPTIONS[FAILURE_RETRY])


@require_gtk
class ConfigureFailureRowTest(unittest.TestCase):
    def _dialog(self, behavior=FAILURE_ASK, wait=0, retries=1, window=0):
        from isoxya.ui.settings.forms.browser_profile import (
            WebDriverConfigDialog,
        )

        dialog = WebDriverConfigDialog(
            parent=None,
            config_dict={
                "browser": "Builtin",
                "browser_type": "builtin",
                "builtin_profile": "Default",
                "default_selector": "XPath",
                "on_run_end_fail": behavior,
                "failure_max_retries": retries,
                "failure_retry_window": window,
                "failure_wait": wait,
            },
            on_saved=lambda *_args: True,
            mode=WebDriverConfigDialog.MODE_PROJECT,
            project_name="Demo",
        )
        self.addCleanup(dialog.destroy)
        dialog.build_page()
        return dialog

    def test_the_configure_form_offers_all_four_choices(self):
        dialog = self._dialog(FAILURE_SKIP)
        self.assertEqual(dialog.failure_row.get_title(), "Behavior")
        self.assertEqual(dialog.failure_model.get_n_items(), 4)
        selected = dialog.failure_values[dialog.failure_row.get_selected()]
        self.assertEqual(selected, FAILURE_SKIP)

    def test_a_changed_choice_is_collected_as_a_setting(self):
        dialog = self._dialog(FAILURE_ASK)
        dialog._loading = False
        captured = []
        dialog._run_project_settings = (
            lambda settings: captured.append(settings) or True)
        dialog.failure_row.set_selected(
            dialog.failure_values.index(FAILURE_END))
        self.assertTrue(dialog._apply_project_config())
        self.assertIn(("on_run_end_fail", FAILURE_END), captured[0])

    def test_the_wait_for_a_decision_has_its_own_row(self):
        dialog = self._dialog(wait=45)
        row = dialog.failure_wait_row
        self.assertEqual(row.get_title(), "Wait for a Decision (seconds)")
        self.assertEqual(int(row.get_value()), 45)
        self.assertIn("project manager", row.get_subtitle())
        self.assertEqual(row.get_adjustment().get_upper(), 86400)

    def test_a_changed_wait_is_collected_as_a_setting(self):
        dialog = self._dialog(wait=0)
        dialog._loading = False
        captured = []
        dialog._run_project_settings = (
            lambda settings: captured.append(settings) or True)
        dialog.failure_wait_row.set_value(120)
        self.assertTrue(dialog._apply_project_config())
        self.assertIn(("failure_wait", "120"), captured[0])

    def test_an_unchanged_wait_is_not_sent(self):
        dialog = self._dialog(wait=30)
        dialog._loading = False
        # With no editor behind it the form compares against defaults.
        dialog._live_config = lambda: dict(dialog.config_dict)
        captured = []
        dialog._run_project_settings = (
            lambda settings: captured.append(settings) or True)
        dialog.failure_row.set_selected(
            dialog.failure_values.index(FAILURE_END))
        dialog._apply_project_config()
        self.assertFalse(any(k == "failure_wait" for k, _v in captured[0]))

    def test_the_retry_limits_have_their_own_rows(self):
        dialog = self._dialog(retries=3, window=45)
        count = dialog.failure_retry_count_row
        window = dialog.failure_retry_window_row
        self.assertEqual(count.get_title(), "Maximum Retries")
        self.assertEqual(int(count.get_value()), 3)
        self.assertEqual(count.get_adjustment().get_upper(), 100)
        self.assertEqual(window.get_title(), "Retry Window (seconds)")
        self.assertEqual(int(window.get_value()), 45)
        self.assertEqual(window.get_adjustment().get_upper(), 86400)

    def test_the_retry_limits_follow_the_failure_behavior(self):
        dialog = self._dialog(behavior=FAILURE_ASK)
        dialog._loading = True
        self.assertFalse(dialog.failure_retry_count_row.get_sensitive())
        self.assertFalse(dialog.failure_retry_window_row.get_sensitive())
        self.assertTrue(dialog.failure_wait_row.get_sensitive())
        dialog.failure_row.set_selected(
            dialog.failure_values.index(FAILURE_RETRY))
        self.assertTrue(dialog.failure_retry_count_row.get_sensitive())
        self.assertTrue(dialog.failure_retry_window_row.get_sensitive())
        self.assertFalse(dialog.failure_wait_row.get_sensitive())
        dialog.failure_row.set_selected(
            dialog.failure_values.index(FAILURE_END))
        self.assertFalse(dialog.failure_retry_count_row.get_sensitive())
        self.assertFalse(dialog.failure_wait_row.get_sensitive())

    def test_changed_retry_limits_are_collected_as_settings(self):
        dialog = self._dialog(behavior=FAILURE_RETRY)
        dialog._loading = False
        captured = []
        dialog._run_project_settings = (
            lambda settings: captured.append(settings) or True)
        dialog.failure_retry_count_row.set_value(4)
        dialog.failure_retry_window_row.set_value(120)
        self.assertTrue(dialog._apply_project_config())
        # Editing a spin row saves immediately, so the manual apply is the
        # final, complete snapshot.
        settings = dict(captured[-1])
        self.assertEqual(settings["failure_max_retries"], "4")
        self.assertEqual(settings["failure_retry_window"], "120")


if __name__ == "__main__":
    unittest.main()
