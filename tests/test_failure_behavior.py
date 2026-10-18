# -*- coding: utf-8 -*-
"""The project's on-run-end-fail setting and both run surfaces."""

import unittest
from types import SimpleNamespace

from tests.support import REPO_ROOT, require_gtk
from webstudio.browser.config import normalize_project_config
from webstudio.settings.failure import (
    FAILURE_ASK, FAILURE_END, FAILURE_RETRY, FAILURE_SKIP,
    failure_behavior, normalize_failure_behavior,
)


class FailureSettingTest(unittest.TestCase):
    def test_known_tokens_are_kept(self):
        for token in (FAILURE_ASK, FAILURE_END, FAILURE_SKIP, FAILURE_RETRY):
            self.assertEqual(normalize_failure_behavior(token), token)

    def test_human_spellings_are_accepted(self):
        self.assertEqual(normalize_failure_behavior("End the run"), FAILURE_END)
        self.assertEqual(normalize_failure_behavior("skip action"), FAILURE_SKIP)
        self.assertEqual(normalize_failure_behavior("retry action"), FAILURE_RETRY)
        self.assertEqual(
            normalize_failure_behavior("Current behavior"), FAILURE_ASK)

    def test_an_unknown_value_falls_back_to_asking(self):
        self.assertEqual(normalize_failure_behavior("sometimes"), FAILURE_ASK)
        self.assertIsNone(normalize_failure_behavior("sometimes", None))

    def test_an_old_project_gets_the_current_behavior(self):
        config = normalize_project_config({"default_selector": "CSS Selector"})
        self.assertEqual(config["on_run_end_fail"], FAILURE_ASK)

    def test_the_project_normalizer_canonicalizes_the_value(self):
        config = normalize_project_config({"on_run_end_fail": "Skip action"})
        self.assertEqual(config["on_run_end_fail"], FAILURE_SKIP)
        config = normalize_project_config({"on_run_end_fail": "nonsense"})
        self.assertEqual(config["on_run_end_fail"], FAILURE_ASK)

    def test_reading_a_config_is_forgiving(self):
        self.assertEqual(
            failure_behavior({"on_run_end_fail": "Retry the failed action"}),
            FAILURE_RETRY)
        self.assertEqual(failure_behavior(None), FAILURE_ASK)


class FailureWaitTest(unittest.TestCase):
    def test_whole_seconds_are_kept(self):
        from webstudio.settings.failure import normalize_failure_wait

        self.assertEqual(normalize_failure_wait(0), 0)
        self.assertEqual(normalize_failure_wait("45"), 45)
        self.assertEqual(normalize_failure_wait(" 60 "), 60)
        self.assertEqual(normalize_failure_wait(30.0), 30)
        self.assertEqual(normalize_failure_wait(86400), 86400)

    def test_anything_else_falls_back(self):
        from webstudio.settings.failure import normalize_failure_wait

        for bad in (None, "", "soon", -1, "-5", 1.5, "2.5", 86401, True,
                    float("inf"), float("nan"), [], {}):
            self.assertEqual(normalize_failure_wait(bad), 0, repr(bad))
            self.assertIsNone(normalize_failure_wait(bad, None), repr(bad))

    def test_a_config_is_read_forgivingly(self):
        from webstudio.settings.failure import failure_wait

        self.assertEqual(failure_wait({"failure_wait": 12}), 12)
        self.assertEqual(failure_wait({}), 0)
        self.assertEqual(failure_wait(None), 0)
        self.assertEqual(failure_wait({"failure_wait": "x"}), 0)

    def test_a_new_project_waits_for_ever(self):
        from webstudio.settings.defaults import DEFAULT_PROJECT_CONFIG

        self.assertEqual(DEFAULT_PROJECT_CONFIG["failure_wait"], 0)

    def test_the_project_normalizer_cleans_it(self):
        self.assertEqual(
            normalize_project_config({"failure_wait": "30"})["failure_wait"],
            30)
        self.assertEqual(
            normalize_project_config({"failure_wait": "x"})["failure_wait"], 0)
        self.assertEqual(normalize_project_config({})["failure_wait"], 0)

    def test_it_belongs_to_the_project_not_the_installation(self):
        from webstudio.settings.execution import BROWSER_SETTING_KEYS

        self.assertIn("failure_wait", BROWSER_SETTING_KEYS)

    def test_every_surface_knows_the_setting(self):
        from webstudio.command_engine.definitions import (
            PROJECT_SETTING_KEYS, PROJECT_SETTING_LABELS,
        )

        self.assertIn("failure_wait", PROJECT_SETTING_KEYS)
        self.assertEqual(PROJECT_SETTING_LABELS["failure_wait"],
                         "Wait for a decision")
        prompt = (REPO_ROOT / "webstudio" / "ai" / "agent" /
                  "default_prompts.py").read_text(encoding="utf-8")
        self.assertIn("failure_wait", prompt)


class EditorFailureBehaviorTest(unittest.TestCase):
    def _host(self, behavior, used=False, test_run=False):
        from webstudio.ui.shell.runner import WindowRunnerMixin

        calls = []

        class Host(WindowRunnerMixin):
            webdriver_config = {"on_run_end_fail": behavior}
            _auto_retry_used = used
            _test_run_on_finish = object() if test_run else None

            def _stop_failed_run(self):
                calls.append("end")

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

    def test_retry_runs_once(self):
        host, calls = self._host(FAILURE_RETRY)
        self.assertTrue(host._apply_failure_behavior(self._event()))
        self.assertEqual(calls, ["retry"])
        self.assertTrue(host._auto_retry_used)
        # A second failure in the same run leaves the user in charge.
        self.assertFalse(host._apply_failure_behavior(self._event()))
        self.assertEqual(calls, ["retry"])

    def test_a_timeout_ends_instead_of_retrying(self):
        host, calls = self._host(FAILURE_RETRY)
        self.assertTrue(
            host._apply_failure_behavior(self._event(timed_out=True)))
        self.assertEqual(calls, ["end"])

    def test_an_ai_test_run_reports_the_failure_instead(self):
        host, calls = self._host(FAILURE_RETRY, test_run=True)
        self.assertFalse(host._apply_failure_behavior(self._event()))
        self.assertEqual(calls, [])


class FailureSettingSurfaceTest(unittest.TestCase):
    def test_configure_exposes_the_combo(self):
        layout = (REPO_ROOT / "webstudio" / "settings" / "ui" / "forms" /
                  "browser_profile" / "layout.py").read_text(encoding="utf-8")
        config = (REPO_ROOT / "webstudio" / "settings" / "ui" / "forms" /
                  "browser_profile" / "config.py").read_text(encoding="utf-8")
        self.assertIn('set_title("On Run End Fail")', layout)
        self.assertIn("FAILURE_LABELS", layout)
        self.assertIn('settings.append(("on_run_end_fail", failure))', config)
        self.assertIn("self.failure_row.set_selected", config)

    def test_the_setting_is_in_the_project_defaults(self):
        from webstudio.settings.defaults import DEFAULT_PROJECT_CONFIG

        self.assertEqual(DEFAULT_PROJECT_CONFIG["on_run_end_fail"], FAILURE_ASK)


@require_gtk
class ConfigureFailureRowTest(unittest.TestCase):
    def _dialog(self, behavior=FAILURE_ASK, wait=0):
        from webstudio.settings.ui.forms.browser_profile import (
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
        self.assertEqual(dialog.failure_row.get_title(), "On Run End Fail")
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


if __name__ == "__main__":
    unittest.main()
