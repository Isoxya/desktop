# -*- coding: utf-8 -*-
"""UX-19: settings destination order, icon, and search."""

import unittest

from tests.support import require_gtk
from webstudio.settings.destinations import (
    DEFAULT_DESTINATION, DESTINATIONS,
)


class DestinationOrderTest(unittest.TestCase):
    def test_destination_order(self):
        self.assertEqual(
            [item[0] for item in DESTINATIONS],
            ["preferences", "ai_settings", "profile_manager", "extensions",
             "recorder", "shortcuts", "about"])

    def test_extensions_icon_uses_an_installed_adwaita_icon(self):
        icons = {item[0]: item[3] for item in DESTINATIONS}
        # An icon the theme does not ship shows as a broken-image mark.
        self.assertEqual(icons["extensions"], "application-x-addon-symbolic")

    def test_default_page_is_preferences(self):
        self.assertEqual(DEFAULT_DESTINATION, "preferences")
        self.assertEqual(DESTINATIONS[0][0], "preferences")


@require_gtk
class SettingsResetRowsTest(unittest.TestCase):
    def test_preferences_offers_safe_and_full_reset(self):
        from webstudio.settings.ui.forms.browser_profile import (
            WebDriverConfigDialog,
        )

        def reset_settings():
            pass

        dialog = WebDriverConfigDialog(
            parent=None,
            config_dict={},
            on_saved=lambda *_args: True,
            on_reset=lambda: None,
            on_reset_settings=reset_settings,
            mode=WebDriverConfigDialog.MODE_APP,
            title="Preferences",
            ui_config={
                "show_variable_thumbnails": True,
                "debug_options": False,
            },
            on_ui_saved=lambda *_args: True,
        )
        self.addCleanup(dialog.destroy)
        dialog.build_page()

        self.assertEqual(
            dialog.reset_settings_row.get_title(), "Restore Default Settings")
        self.assertEqual(dialog.reset_settings_button.get_label(), "Restore")
        self.assertIs(dialog.on_reset_settings, reset_settings)
        self.assertEqual(
            dialog.full_reset_row.get_title(),
            "Reset Application to Defaults")

    def _tour_dialog(self, stage):
        import copy
        from types import SimpleNamespace
        from unittest import mock

        from webstudio.settings import onboarding
        from webstudio.settings.ui.forms.browser_profile import (
            WebDriverConfigDialog,
        )

        store = {"onboarding": {"stage": stage}}
        for name, side in (
                ("read_app_settings", lambda: copy.deepcopy(store)),
                ("write_app_settings",
                 lambda data: store.update(copy.deepcopy(data)) or True)):
            patcher = mock.patch.object(onboarding, name, side_effect=side)
            patcher.start()
            self.addCleanup(patcher.stop)
        before = list(onboarding._listeners)
        self.addCleanup(
            lambda: onboarding._listeners.__setitem__(slice(None), before))

        calls = []
        app = SimpleNamespace(
            start_onboarding=lambda: calls.append("start"),
            stop_onboarding=lambda: calls.append("stop"))
        dialog = WebDriverConfigDialog(
            parent=None,
            config_dict={},
            on_saved=lambda *_args: True,
            mode=WebDriverConfigDialog.MODE_APP,
            title="Preferences",
            ui_config={
                "show_variable_thumbnails": True,
                "debug_options": False,
            },
            on_ui_saved=lambda *_args: True,
        )
        self.addCleanup(dialog.destroy)
        dialog.parent_window = SimpleNamespace(
            get_application=lambda: app, _settings_window=None)
        dialog.build_page()
        return dialog, calls

    def test_tour_switch_follows_the_saved_stage(self):
        from webstudio.settings.onboarding import DONE

        dialog, _calls = self._tour_dialog("welcome")
        self.assertEqual(dialog.tour_row.get_title(), "Interface Tour")
        self.assertTrue(dialog.tour_row.get_active())
        dialog, _calls = self._tour_dialog(DONE)
        self.assertFalse(dialog.tour_row.get_active())

    def test_turning_the_tour_on_starts_it_and_off_stops_it(self):
        from webstudio.settings.onboarding import DONE

        dialog, calls = self._tour_dialog(DONE)
        dialog.tour_row.set_active(True)
        self.assertEqual(calls, ["start"])
        dialog.tour_row.set_active(False)
        self.assertEqual(calls, ["start", "stop"])

    def test_the_switch_turns_off_when_the_tour_finishes(self):
        from webstudio.settings.onboarding import DONE, set_onboarding_stage

        dialog, calls = self._tour_dialog("editor")
        self.assertTrue(dialog.tour_row.get_active())
        set_onboarding_stage(DONE)
        self.assertFalse(dialog.tour_row.get_active())
        self.assertEqual(calls, [])


@require_gtk
class DestinationSearchTest(unittest.TestCase):
    def test_search_still_filters(self):
        from webstudio.settings.ui.window import SettingsWindow

        original_select = SettingsWindow.select
        SettingsWindow.select = lambda self, destination: None
        try:
            window = SettingsWindow(None)
        finally:
            SettingsWindow.select = original_select
        self.addCleanup(window.destroy)

        window.search_entry.set_text("ext")
        self.assertTrue(window._sidebar_filter(window._rows["extensions"]))
        self.assertFalse(
            window._sidebar_filter(window._rows["preferences"]))


@require_gtk
class AboutPageLicenseTest(unittest.TestCase):
    def test_the_about_page_has_a_gpl3_license_group(self):
        from webstudio.settings.ui.pages.about import (
            AboutPage, LICENSE_SPDX,
        )

        page = AboutPage().build_page()

        def titles_in(widget):
            found = []
            child = widget.get_first_child()
            while child is not None:
                getter = getattr(child, "get_title", None)
                if callable(getter):
                    try:
                        found.append(getter())
                    except Exception:
                        pass
                found.extend(titles_in(child))
                child = child.get_next_sibling()
            return found

        self.assertIn("License", titles_in(page))
        self.assertEqual(LICENSE_SPDX, "GPL-3.0-or-later")
        text = AboutPage()._license_text()
        self.assertIn("GNU GENERAL PUBLIC LICENSE", text)
        self.assertIn("Version 3, 29 June 2007", text)

        from gi.repository import Adw

        dialog = AboutPage()._build_license_dialog()
        self.assertIsInstance(dialog, Adw.Dialog)
        self.assertIsNotNone(dialog.get_child())


if __name__ == "__main__":
    unittest.main()
