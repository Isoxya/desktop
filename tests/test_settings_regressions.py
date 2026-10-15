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
            ["preferences", "ai_settings", "profile_manager", "subflows",
             "recorder", "shortcuts", "about"])

    def test_subflow_icon_uses_an_installed_adwaita_icon(self):
        icons = {item[0]: item[3] for item in DESTINATIONS}
        # branch-arrow-symbolic never shipped with Adwaita, so the row showed
        # a broken-image mark.  view-list-symbolic is part of the theme.
        self.assertEqual(icons["subflows"], "view-list-symbolic")
        self.assertNotEqual(icons["subflows"], "branch-arrow-symbolic")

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

        window.search_entry.set_text("sub")
        self.assertTrue(window._sidebar_filter(window._rows["subflows"]))
        self.assertFalse(
            window._sidebar_filter(window._rows["preferences"]))


if __name__ == "__main__":
    unittest.main()
