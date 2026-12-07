# -*- coding: utf-8 -*-
"""Project resolution settings, command validation and change warnings."""

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from isoxya.command_engine.builders import settings_command
from isoxya.command_engine.engine import carry_out
from isoxya.command_engine.language import CommandError
from isoxya.command_engine.definitions import (
    PROJECT_SETTING_KEYS, PROJECT_SETTING_LABELS,
)
from isoxya.browser.config import normalize_project_config
from isoxya.projects.core import load_project_config, save_app_state
from isoxya.runs.session import RunSession
from isoxya.settings.defaults import DEFAULT_PROJECT_CONFIG
from isoxya.settings.project_resolution import (
    DEFAULT_PROJECT_HEIGHT, DEFAULT_PROJECT_WIDTH,
    format_project_resolution, normalize_project_resolution,
    parse_project_resolution, project_resolution, project_resolution_label,
    project_resolution_text, resolution_label,
)
from isoxya.ui.shell.project_resolution_warning import (
    command_project_resolution_change, confirm_project_resolution_change,
    project_hard_action_names,
)
from tests.actions.test_command_engine import FakeTarget
from tests.runs.test_run_session import FakeHeadless
from tests.support import DEFAULT_WEBDRIVER_CONFIG, REPO_ROOT


class ProjectResolutionParsingTest(unittest.TestCase):
    def test_parses_spellings_and_canonicalises(self):
        self.assertEqual(parse_project_resolution("1024x720"), (1024, 720))
        self.assertEqual(parse_project_resolution(" 1280 X 800 "), (1280, 800))
        self.assertEqual(parse_project_resolution("1440 × 900"), (1440, 900))
        self.assertEqual(
            format_project_resolution(1440, 900), "1440x900")
        self.assertEqual(
            normalize_project_resolution("1440 × 900"), "1440x900")
        self.assertEqual(normalize_project_resolution("nope"), "1024x720")

    def test_rejects_values_outside_the_supported_range(self):
        self.assertEqual(parse_project_resolution("240x240"), (240, 240))
        self.assertEqual(parse_project_resolution("7680x7680"), (7680, 7680))
        for value in (None, 1024, "", "239x720", "1024x239",
                      "7681x720", "1024x7681", "1024", "1024*720"):
            self.assertIsNone(parse_project_resolution(value), value)

    def test_project_config_defaults_and_normalizes_resolution(self):
        self.assertEqual(
            DEFAULT_PROJECT_CONFIG["project_resolution"], "1024x720")
        self.assertEqual(
            normalize_project_config({})["project_resolution"], "1024x720")
        self.assertEqual(
            normalize_project_config({
                "project_resolution": "1440 × 900",
            })["project_resolution"], "1440x900")
        self.assertEqual(
            normalize_project_config({
                "project_resolution": "wide",
            })["project_resolution"], "1024x720")

    def test_project_resolution_helpers_use_defaults_for_invalid_data(self):
        self.assertEqual(
            project_resolution({}), (DEFAULT_PROJECT_WIDTH,
                                     DEFAULT_PROJECT_HEIGHT))
        self.assertEqual(project_resolution({"project_resolution": "bad"}),
                         (DEFAULT_PROJECT_WIDTH, DEFAULT_PROJECT_HEIGHT))
        self.assertEqual(project_resolution_text({}), "1024x720")
        self.assertEqual(project_resolution_label({}), "1024 × 720")
        self.assertEqual(resolution_label(1440, 900), "1440 × 900")

    def test_resolution_is_a_project_setting(self):
        self.assertIn("project_resolution", PROJECT_SETTING_KEYS)
        self.assertEqual(
            PROJECT_SETTING_LABELS["project_resolution"],
            "Project resolution")


class ProjectResolutionSaveTest(unittest.TestCase):
    def test_saved_project_config_keeps_canonical_resolution(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "demo.isy")
            self.assertTrue(save_app_state(
                path, [], {}, {
                    "project_resolution": "1440 × 900",
                }))
            config = load_project_config(path, DEFAULT_WEBDRIVER_CONFIG)
            self.assertEqual(config["project_resolution"], "1440x900")


class ProjectResolutionCommandTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.target = FakeTarget(self.directory.name)

    def test_settings_set_stores_canonical_resolution(self):
        outcome = carry_out(
            self.target,
            settings_command([("project_resolution", "1280 × 800")]))
        self.assertEqual(
            self.target.webdriver_config["project_resolution"], "1280x800")
        self.assertIn("Project resolution", str(outcome))

    def test_settings_set_rejects_an_out_of_range_resolution(self):
        with self.assertRaises(CommandError):
            carry_out(
                self.target,
                settings_command([("project_resolution", "9000x720")]))
        self.assertEqual(
            self.target.webdriver_config["project_resolution"], "1024x720")


class _ActionHost:
    def __init__(self, main_actions, local_subflows=None, active=None,
                 config=None):
        self._main_actions = main_actions
        self.local_subflows = list(local_subflows or [])
        self.webdriver_config = {
            "project_resolution": "1024x720",
        }
        if config:
            self.webdriver_config.update(config)
        self._active = active
        if active:
            record = next(
                item for item in self.local_subflows
                if item["name"] == active)
            self.actions = record["actions"]
        else:
            self.actions = self._main_actions

    def sync_active_local(self):
        if not self._active:
            return
        record = next(
            item for item in self.local_subflows
            if item["name"] == self._active)
        record["actions"] = self.actions

    def main_document(self):
        return {"actions": self._main_actions}


class ProjectResolutionWarningTest(unittest.TestCase):
    def test_scans_hard_actions_in_uncalled_project_subflows(self):
        host = _ActionHost(
            [{"id": "a1", "name": "Comment"}],
            [{
                "id": "Hidden",
                "name": "Hidden",
                "actions": [{
                    "id": "a2", "name": "Click_Coordinates",
                }],
            }])
        self.assertEqual(
            project_hard_action_names(host), ("Click_Coordinates",))

    def test_scans_the_open_subflow_and_the_main_workflow(self):
        host = _ActionHost(
            [{"id": "m1", "name": "Hover_Coordinates"}],
            [
                {
                    "id": "Active",
                    "name": "Active",
                    "actions": [{
                        "id": "s1", "name": "Drag_and_Drop_Coordinates",
                    }],
                },
                {
                    "id": "Other",
                    "name": "Other",
                    "actions": [{
                        "id": "s2", "name": "Press_Keys",
                    }],
                },
            ],
            active="Active")
        self.assertEqual(
            project_hard_action_names(host),
            ("Hover_Coordinates", "Drag_and_Drop_Coordinates", "Press_Keys"))

    def test_ignores_projects_without_hard_actions(self):
        host = _ActionHost([
            {"id": "a1", "name": "Click_Element"},
            {"id": "a2", "name": "Scroll_to_Element"},
        ])
        self.assertEqual(project_hard_action_names(host), ())

    def test_command_change_recognises_only_a_different_valid_resolution(self):
        host = SimpleNamespace(
            webdriver_config={"project_resolution": "1024x720"})
        self.assertEqual(
            command_project_resolution_change(
                host, r"settings\set\project_resolution=1280 × 800"),
            ((1024, 720), (1280, 800)))
        self.assertIsNone(command_project_resolution_change(
            host, r"settings\set\project_resolution=1024x720"))
        self.assertIsNone(command_project_resolution_change(
            host, r"settings\set\project_resolution=bad"))
        self.assertIsNone(command_project_resolution_change(
            host, r"settings\set\default_selector=ID"))

    def test_confirmation_flow_opens_once_and_resumes_only_on_confirm(self):
        host = _ActionHost([{
            "id": "a1", "name": "Click_Coordinates",
        }])
        confirmed = []
        cancelled = []
        with mock.patch(
                "isoxya.ui.shell.project_resolution_warning."
                "present_project_resolution_warning") as present:
            intercepted = confirm_project_resolution_change(
                host, (1024, 720), (1280, 800),
                lambda: confirmed.append("yes"),
                lambda: cancelled.append("no"))
            self.assertTrue(intercepted)
            self.assertTrue(host._resolution_warning_open)
            args = present.call_args.args
            self.assertEqual(args[1], (1024, 720))
            self.assertEqual(args[2], (1280, 800))
            self.assertEqual(args[3], ("Click_Coordinates",))
            # A second request while the dialog is open is ignored.
            self.assertTrue(confirm_project_resolution_change(
                host, (1024, 720), (1280, 800), lambda: None))
            self.assertEqual(present.call_count, 1)
            args[4]()
            self.assertEqual(confirmed, ["yes"])
            self.assertEqual(cancelled, [])
            self.assertFalse(host._resolution_warning_open)

    def test_confirmation_flow_cancels_without_resuming(self):
        host = _ActionHost([{
            "id": "a1", "name": "Press_Keys",
        }])
        confirmed = []
        cancelled = []
        with mock.patch(
                "isoxya.ui.shell.project_resolution_warning."
                "present_project_resolution_warning") as present:
            confirm_project_resolution_change(
                host, (1024, 720), (1280, 800),
                lambda: confirmed.append("yes"),
                lambda: cancelled.append("no"))
            present.call_args.args[5]()
            self.assertEqual(confirmed, [])
            self.assertEqual(cancelled, ["no"])
            self.assertFalse(host._resolution_warning_open)

    def test_no_warning_without_hard_actions(self):
        host = _ActionHost([{
            "id": "a1", "name": "Click_Element",
        }])
        with mock.patch(
                "isoxya.ui.shell.project_resolution_warning."
                "present_project_resolution_warning") as present:
            self.assertFalse(confirm_project_resolution_change(
                host, (1024, 720), (1280, 800), lambda: None))
            present.assert_not_called()


class _ResolutionHeadless(FakeHeadless):
    def __init__(self):
        super().__init__()
        self.applied = []

    def apply_project_resolution(self, config):
        self.applied.append(config)


class RunSessionResolutionTest(unittest.TestCase):
    def test_prepare_applies_the_project_resolution_to_headless(self):
        config = {"project_resolution": "1280x800"}
        session = RunSession(
            "/tmp/example.isy", "example",
            [{"name": "Comment"}], {}, config,
            headless_factory=_ResolutionHeadless)
        headless = session.prepare()
        self.assertEqual(headless.applied, [config])
        self.assertIs(headless.webdriver_config, config)


class ProjectResolutionIntegrationTest(unittest.TestCase):
    def test_editor_and_palette_intercept_resolution_changes(self):
        history = (
            REPO_ROOT / "isoxya" / "ui" / "shell" / "history.py"
        ).read_text(encoding="utf-8")
        palette = (
            REPO_ROOT / "isoxya" / "ui" / "palette" / "panel.py"
        ).read_text(encoding="utf-8")
        config = (
            REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
            "browser_profile" / "config.py"
        ).read_text(encoding="utf-8")
        layout = (
            REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
            "browser_profile" / "layout.py"
        ).read_text(encoding="utf-8")
        for source in (history, palette):
            self.assertIn("command_project_resolution_change(", source)
            self.assertIn("confirm_project_resolution_change(", source)
        self.assertIn('"project_resolution_confirmed": True', history)
        self.assertIn("on_resolution_applied", config)
        self.assertIn("present_project_resolution_warning(", config)
        self.assertIn("resolution_confirmed=True", config)
        self.assertIn('resolution_row.set_title("Project Resolution")', layout)
        self.assertIn(
            'resolution_row.connect("apply", self.on_resolution_applied)',
            layout)
        self.assertIn(
            "resolution_row.set_text(project_resolution_label(",
            layout)


if __name__ == "__main__":
    unittest.main()
