# -*- coding: utf-8 -*-
"""The persisted onboarding stage and the tour entry points."""

import copy
import unittest
from unittest import mock

from tests.support import REPO_ROOT
from webstudio.settings import onboarding


class OnboardingStageTest(unittest.TestCase):
    def setUp(self):
        self.data = {"ui_preferences": {"show_variable_thumbnails": False}}

        def read():
            return copy.deepcopy(self.data)

        def write(value):
            self.data = copy.deepcopy(value)
            return True

        patcher_read = mock.patch.object(
            onboarding, "read_app_settings", side_effect=read)
        patcher_write = mock.patch.object(
            onboarding, "write_app_settings", side_effect=write)
        patcher_read.start()
        patcher_write.start()
        self.addCleanup(patcher_read.stop)
        self.addCleanup(patcher_write.stop)

    def test_a_new_installation_starts_at_welcome(self):
        self.assertEqual(onboarding.onboarding_stage(), onboarding.WELCOME)
        self.assertFalse(onboarding.onboarding_done())

    def test_each_stage_round_trips_and_keeps_other_settings(self):
        for stage in (onboarding.MANAGER, onboarding.EDITOR,
                      onboarding.DONE):
            self.assertTrue(onboarding.set_onboarding_stage(stage))
            self.assertEqual(onboarding.onboarding_stage(), stage)
        self.assertTrue(onboarding.onboarding_done())
        self.assertEqual(self.data["ui_preferences"],
                         {"show_variable_thumbnails": False})

    def test_a_legacy_settings_stage_counts_as_done(self):
        self.data["onboarding"] = {"stage": "settings"}
        self.assertEqual(onboarding.onboarding_stage(), onboarding.DONE)

    def test_views_are_remembered_and_can_be_reset(self):
        self.assertEqual(onboarding.views_seen(), [])
        onboarding.mark_view_seen("browser")
        onboarding.mark_view_seen("ai")
        self.assertEqual(onboarding.views_seen(), ["ai", "browser"])
        self.assertTrue(onboarding.view_seen("ai"))
        self.assertEqual(self.data["ui_preferences"],
                         {"show_variable_thumbnails": False})
        onboarding.mark_all_views_seen()
        self.assertEqual(onboarding.views_seen(), list(onboarding.VIEWS))
        onboarding.reset_views()
        self.assertEqual(onboarding.views_seen(), [])
        with self.assertRaises(ValueError):
            onboarding.mark_view_seen("nowhere")

    def test_changing_the_stage_keeps_the_seen_views(self):
        onboarding.mark_view_seen("library")
        onboarding.set_onboarding_stage(onboarding.EDITOR)
        self.assertEqual(onboarding.views_seen(), ["library"])

    def test_an_invalid_stage_is_refused(self):
        with self.assertRaises(ValueError):
            onboarding.set_onboarding_stage("later")

    def test_an_older_or_broken_section_falls_back_to_welcome(self):
        self.data["onboarding"] = {"stage": "somewhere"}
        self.assertEqual(onboarding.onboarding_stage(), onboarding.WELCOME)
        self.data["onboarding"] = "broken"
        self.assertEqual(onboarding.onboarding_stage(), onboarding.WELCOME)

    def test_listeners_hear_stage_changes_and_can_unsubscribe(self):
        heard = []
        gone = []

        def keep(stage):
            heard.append(stage)

        def drop(stage):
            gone.append(stage)
            return False

        before = list(onboarding._listeners)
        self.addCleanup(lambda: onboarding._listeners.__setitem__(
            slice(None), before))
        onboarding.add_stage_listener(keep)
        onboarding.add_stage_listener(drop)
        onboarding.set_onboarding_stage(onboarding.EDITOR)
        onboarding.set_onboarding_stage(onboarding.DONE)
        self.assertEqual(heard, [onboarding.EDITOR, onboarding.DONE])
        self.assertEqual(gone, [onboarding.EDITOR])

    def test_a_failed_write_is_reported(self):
        with mock.patch.object(
                onboarding, "write_app_settings", return_value=False):
            self.assertFalse(
                onboarding.set_onboarding_stage(onboarding.EDITOR))


class OnboardingEntryPointTest(unittest.TestCase):
    def test_startup_starts_the_manager_tour(self):
        source = (REPO_ROOT / "webstudio" / "main.py").read_text(
            encoding="utf-8")
        self.assertIn("_show_onboarding_on_manager", source)
        self.assertIn("_maybe_show_editor_onboarding", source)
        self.assertNotIn("_maybe_show_settings_onboarding", source)
        self.assertIn("set_onboarding_stage", source)
        self.assertIn("start_interface_tour", source)

    def test_the_editor_opens_its_tour(self):
        source = (REPO_ROOT / "webstudio" / "main.py").read_text(
            encoding="utf-8")
        self.assertIn("if onboarding_stage() == EDITOR", source)

    def test_preferences_has_an_interface_tour_switch(self):
        layout = (REPO_ROOT / "webstudio" / "settings" / "ui" / "forms" /
                  "browser_profile" / "layout.py").read_text(encoding="utf-8")
        self.assertIn('"Interface Tour"', layout)
        self.assertIn("Adw.SwitchRow()", layout)
        self.assertIn("_on_tour_toggled", layout)
        self.assertNotIn('label="Replay"', layout)
        main = (REPO_ROOT / "webstudio" / "main.py").read_text(encoding="utf-8")
        self.assertIn("def start_onboarding", main)
        self.assertIn("def stop_onboarding", main)
        self.assertNotIn("def replay_onboarding", main)

    def test_the_tour_carries_on_across_every_window(self):
        main = (REPO_ROOT / "webstudio" / "main.py").read_text(encoding="utf-8")
        self.assertIn("_on_manager_tour_finished", main)
        self.assertNotIn("open_settings_window", main)
        self.assertIn("show_view_tutorial", main)

    def test_each_view_opens_its_tutorial_the_first_time(self):
        def source(*parts):
            return (REPO_ROOT.joinpath(*parts)).read_text(encoding="utf-8")

        panel = source("webstudio", "ai", "ui", "panel.py")
        self.assertIn("self._schedule_view_tutorial(", panel)
        sidebar = source("webstudio", "ui", "shell", "sidebar.py")
        self.assertIn('self._schedule_view_tutorial("library")', sidebar)
        self.assertIn('self._schedule_view_tutorial("browser")', sidebar)
        session = source("webstudio", "ui", "shell", "session.py")
        self.assertIn('"settings"', session)
        self.assertIn("show_view_tutorial", session)

    def test_the_editor_tour_no_longer_drives_the_ui(self):
        tour = (REPO_ROOT / "webstudio" / "ui" / "onboarding.py").read_text(
            encoding="utf-8")
        for call in ("show_center_view", "on_toggle_var_sidebar",
                     "_show_panel", "settings.select"):
            self.assertNotIn(call, tour)

    def test_the_tour_has_no_accent_color_and_no_card_popup(self):
        tour = (REPO_ROOT / "webstudio" / "ui" / "onboarding.py").read_text(
            encoding="utf-8")
        self.assertNotIn("suggested-action", tour)
        self.assertNotIn("accent", tour.lower())
        self.assertNotIn("tour-card", tour)
        self.assertIn("tour-floating", tour)

        styles = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                  "style_panels.py").read_text(encoding="utf-8")
        start = styles.index("first-run interface tour")
        block = styles[start:start + 1600]
        self.assertNotIn("@accent_color", block)
        self.assertNotIn("tour-card", styles)
        self.assertIn("#ffffff", block)
        self.assertIn("text-shadow", block)
        self.assertIn("rgba(0, 0, 0, 0.95)", block)


if __name__ == "__main__":
    unittest.main()
