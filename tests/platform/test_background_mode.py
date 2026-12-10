# -*- coding: utf-8 -*-
"""Keeping the application running after its last window is closed."""

import os
import unittest
from types import SimpleNamespace
from unittest import mock

from gi.repository import GLib

from tests.support import require_gtk
from isoxya.ui import background_portal


class PortalTest(unittest.TestCase):
    def sent(self):
        calls = []

        def record(method, parameters):
            calls.append((method, parameters))
            return True

        patcher = mock.patch.object(background_portal, "_call", record)
        patcher.start()
        self.addCleanup(patcher.stop)
        return calls

    def test_asking_to_run_in_the_background_names_a_reason(self):
        calls = self.sent()
        self.assertTrue(background_portal.request_background("because"))
        method, parameters = calls[0]
        self.assertEqual(method, "RequestBackground")
        self.assertEqual(parameters.get_type_string(), "(sa{sv})")
        window, options = parameters.unpack()
        self.assertEqual(window, "")
        self.assertEqual(options["reason"], "because")
        self.assertFalse(options["autostart"])
        self.assertFalse(options["dbus-activatable"])

    def test_the_default_reason_says_how_to_stop_it(self):
        calls = self.sent()
        background_portal.request_background()
        reason = calls[0][1].unpack()[1]["reason"]
        self.assertIn("quit", reason)

    def test_the_status_is_a_message_or_nothing(self):
        calls = self.sent()
        background_portal.set_status("Running in the background")
        background_portal.set_status("")
        background_portal.set_status(None)
        self.assertEqual([c[0] for c in calls], ["SetStatus"] * 3)
        self.assertEqual(calls[0][1].get_type_string(), "(a{sv})")
        self.assertEqual([c[1].unpack()[0]["message"] for c in calls],
                         ["Running in the background", "", ""])

    def test_no_session_bus_is_not_an_error(self):
        with mock.patch.object(
                background_portal.Gio, "bus_get_sync",
                side_effect=GLib.Error("no bus")):
            self.assertFalse(background_portal.request_background())
            self.assertFalse(background_portal.set_status("x"))


class PlatformBackgroundTest(unittest.TestCase):
    @require_gtk
    def test_windows_does_not_use_the_linux_portal(self):
        from isoxya.main import IsoxyaApp

        app = SimpleNamespace(
            _background_portal_enabled=IsoxyaApp._background_portal_enabled)
        with mock.patch(
                "isoxya.platform.notifications.background_mode",
                return_value="tray"), mock.patch.object(
                    background_portal, "request_background") as request:
            IsoxyaApp.background_mode_changed(app, True)
        request.assert_not_called()

    @require_gtk
    def test_linux_still_asks_the_portal(self):
        from isoxya.main import IsoxyaApp

        app = SimpleNamespace(
            _background_portal_enabled=IsoxyaApp._background_portal_enabled)
        with mock.patch(
                "isoxya.platform.notifications.background_mode",
                return_value="portal"), mock.patch.object(
                    background_portal, "request_background") as request:
            IsoxyaApp.background_mode_changed(app, True)
        request.assert_called_once_with()

    @require_gtk
    def test_an_unavailable_backend_ignores_a_saved_preference(self):
        from isoxya.main import IsoxyaApp

        app = SimpleNamespace(_main_window=None)
        with mock.patch(
                "isoxya.platform.notifications."
                "background_preference_supported",
                return_value=False), mock.patch(
                    "isoxya.settings.ui_preferences.load_ui_preferences",
                    return_value={"run_in_background": True}):
            self.assertFalse(IsoxyaApp._background_enabled(app))


class PreferenceHookTest(unittest.TestCase):
    """The editor tells the application when the preference is switched."""

    def editor(self):
        from isoxya.ui.shell.session import WindowSessionMixin

        told = []
        application = SimpleNamespace(
            background_mode_changed=lambda enabled: told.append(enabled))

        class Editor(WindowSessionMixin):
            def __init__(self):
                self.application_state = SimpleNamespace(
                    set_ui_preferences=lambda config: None)

            def get_application(self):
                return application

            def _schedule_ui_preferences_save(self):
                pass

        return Editor(), told

    def test_only_a_change_is_passed_on(self):
        editor, told = self.editor()
        editor.on_ui_preferences_saved({"run_in_background": False})
        self.assertEqual(told, [])
        editor.on_ui_preferences_saved({"run_in_background": True})
        editor.on_ui_preferences_saved({"run_in_background": True,
                                        "debug_options": True})
        editor.on_ui_preferences_saved({"run_in_background": False})
        self.assertEqual(told, [True, False])

    def test_an_application_without_the_hook_is_fine(self):
        editor, _told = self.editor()
        editor.get_application = lambda: SimpleNamespace()
        editor.on_ui_preferences_saved({"run_in_background": True})


@unittest.skipUnless(os.environ.get("ISOXYA_GTK_TESTS") == "1",
                     "opt-in GTK test")
class PreferencesPageTest(unittest.TestCase):
    @require_gtk
    def test_the_page_has_a_switch_that_saves_at_once(self):
        from isoxya.ui.settings.forms.browser_profile import (
            WebDriverConfigDialog,
        )

        saved = []
        dialog = WebDriverConfigDialog(
            parent=None, config_dict={}, on_saved=lambda *_a: True,
            on_reset=lambda: None, on_reset_settings=lambda: None,
            mode=WebDriverConfigDialog.MODE_APP, title="Preferences",
            ui_config={"show_variable_thumbnails": True,
                       "debug_options": False, "run_in_background": False},
            on_ui_saved=lambda config, _name: saved.append(dict(config)))
        self.addCleanup(dialog.destroy)
        dialog.build_page()
        row = dialog.background_row
        self.assertEqual(row.get_title(), "Keep Running in the Background")
        self.assertFalse(row.get_active())
        row.set_active(True)
        self.assertTrue(saved[-1]["run_in_background"])
        with mock.patch.object(
                dialog, "_configured_trigger_count", return_value=0):
            row.set_active(False)
        self.assertFalse(saved[-1]["run_in_background"])
        self.assertEqual(dialog.background_group.get_title(), "Background")


class ShortcutTest(unittest.TestCase):
    def test_quit_is_a_shortcut_with_a_handler(self):
        from isoxya.app.shortcut_registry import BY_ID
        from isoxya.ui.shell import shortcut_actions

        self.assertEqual(BY_ID["quit"].accels, ("<Control>q",))
        self.assertIn("quit", shortcut_actions.HANDLERS)

    def test_the_handler_asks_the_application(self):
        from isoxya.ui.shell import shortcut_actions

        told = []
        window = SimpleNamespace(get_application=lambda: SimpleNamespace(
            quit_completely=lambda: told.append(True)))
        self.assertTrue(shortcut_actions.quit_app(window))
        self.assertEqual(told, [True])
        bare = SimpleNamespace(get_application=lambda: SimpleNamespace())
        self.assertFalse(shortcut_actions.quit_app(bare))


if __name__ == "__main__":
    unittest.main()
