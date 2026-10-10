# -*- coding: utf-8 -*-
"""Keeping the application running after its last window is closed."""

import os
import unittest
from types import SimpleNamespace
from unittest import mock

from gi.repository import GLib

from tests.support import require_gtk
from tests.test_close_editor import _spin, run_app
from webstudio.ui import background_portal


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


class PreferenceHookTest(unittest.TestCase):
    """The editor tells the application when the preference is switched."""

    def editor(self):
        from webstudio.ui.shell.session import WindowSessionMixin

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


@unittest.skipUnless(os.environ.get("WEBSTUDIO_GTK_TESTS") == "1",
                     "opt-in GTK test")
class BackgroundBehaviourTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(
            background_portal, "_call", lambda method, parameters: True)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def prepare(app, enabled):
        app._background_enabled = lambda: enabled
        app.notices = []
        app.send_notification = (
            lambda ident, note: app.notices.append((ident, note)))
        app.withdrawn = []
        app.withdraw_notification = lambda ident: app.withdrawn.append(ident)

    @require_gtk
    def test_closing_the_last_window_keeps_running_when_asked(self):
        def checks(app, editor):
            self.prepare(app, True)
            app.close_editor(editor)
            _spin(200)
            self.assertEqual(app.calls, [])
            self.assertTrue(app._background)
            self.assertTrue(app._held)
            self.assertIsNone(app._main_window)
            self.assertEqual([i for i, _n in app.notices], ["background"])
            note = app.notices[0][1]
            self.assertEqual(note.__class__.__name__, "Notification")

        run_app(checks)

    @require_gtk
    def test_without_the_preference_the_application_still_quits(self):
        def checks(app, editor):
            self.prepare(app, False)
            app.close_editor(editor)
            _spin(200)
            self.assertEqual(app.calls, ["quit"])
            self.assertFalse(app._background)
            self.assertFalse(app._held)
            self.assertEqual(app.notices, [])

        run_app(checks)

    @require_gtk
    def test_the_notice_is_shown_once_not_every_time(self):
        def checks(app, editor):
            self.prepare(app, True)
            app._enter_background()
            app._leave_background()
            app._enter_background()
            self.assertEqual(len(app.notices), 1)

        run_app(checks)

    @require_gtk
    def test_opening_it_again_brings_back_the_project_manager(self):
        def checks(app, editor):
            self.prepare(app, True)
            app.close_editor(editor)
            _spin(200)
            self.assertTrue(app._background and app._held)
            app.open_project_manager = lambda: app.calls.append("manager")
            app._show_onboarding_on_manager = lambda: False
            app._build_editor_in_background = lambda: False
            app.do_activate()
            _spin(100)
            self.assertEqual(app.calls, ["manager"])
            self.assertFalse(app._background)
            self.assertFalse(app._held)
            self.assertEqual(app.withdrawn, ["background"])

        run_app(checks)

    @require_gtk
    def test_closing_the_startup_manager_also_goes_to_the_background(self):
        from gi.repository import Gtk

        def checks(app, editor):
            self.prepare(app, True)
            # The pre-built editor is hidden until a project is opened.
            editor.set_visible(False)
            manager = Gtk.Window(application=app)
            manager.present()
            app._project_manager_window = manager
            _spin(100)
            self.assertFalse(app._on_project_manager_close_request(manager))
            _spin(200)
            self.assertEqual(app.calls, [])
            self.assertTrue(app._background and app._held)
            # What nobody needs while hidden is let go.
            self.assertIsNone(app._main_window)

        run_app(checks)

    @require_gtk
    def test_quitting_completely_ignores_the_preference(self):
        def checks(app, editor):
            self.prepare(app, True)
            editor.close = lambda: app.close_editor(editor)
            app.quit_completely()
            _spin(200)
            self.assertEqual(app.calls, ["quit"])
            self.assertFalse(app._background)
            self.assertFalse(app._held)

        run_app(checks)

    @require_gtk
    def test_quitting_completely_with_nothing_open_just_quits(self):
        def checks(app, editor):
            self.prepare(app, True)
            editor.set_visible(False)
            app.quit_completely()
            self.assertEqual(app.calls, ["quit"])

        run_app(checks)

    @require_gtk
    def test_quitting_completely_closes_the_editor_even_with_a_manager_open(
            self):
        from gi.repository import Gtk

        def checks(app, editor):
            self.prepare(app, False)
            manager = Gtk.Window(application=app)
            manager.present()
            app._project_manager_window = manager
            _spin(100)
            editor.close = lambda: app.close_editor(editor)
            app.quit_completely()
            _spin(200)
            self.assertEqual(app.calls, ["quit"])

        run_app(checks)

    @require_gtk
    def test_a_cancelled_quit_leaves_the_application_as_it_was(self):
        def checks(app, editor):
            app.quit_completely = app.quit_completely
            app._quitting = True
            app.cancel_quit()
            self.assertFalse(app._quitting)

        run_app(checks)

    @require_gtk
    def test_the_preference_is_read_after_saving_what_was_just_toggled(self):
        from webstudio.settings import ui_preferences

        def checks(app, editor):
            order = []
            editor._flush_ui_preferences_now = lambda: order.append("flush")
            with mock.patch.object(
                    ui_preferences, "load_ui_preferences",
                    lambda: order.append("load")
                    or {"run_in_background": True}):
                self.assertTrue(type(app)._background_enabled(app))
            self.assertEqual(order, ["flush", "load"])

        run_app(checks)

    @require_gtk
    def test_switching_it_on_asks_the_desktop_off_does_not(self):
        calls = []

        def checks(app, editor):
            with mock.patch.object(
                    background_portal, "request_background",
                    lambda *a, **k: calls.append("asked")):
                app.background_mode_changed(False)
                self.assertEqual(calls, [])
                app.background_mode_changed(True)
            self.assertEqual(calls, ["asked"])

        run_app(checks)

    @require_gtk
    def test_the_two_notice_buttons_do_what_they_say(self):
        def checks(app, editor):
            self.prepare(app, True)
            self.assertIsNotNone(app.lookup_action("show"))
            self.assertIsNotNone(app.lookup_action("quit-completely"))
            editor.set_visible(False)
            app.lookup_action("quit-completely").activate(None)
            self.assertEqual(app.calls, ["quit"])
            self.assertEqual(
                app.get_accels_for_action("app.quit-completely"),
                ["<Control>q"])

        run_app(checks)

    @require_gtk
    def test_the_real_application_ends_by_itself_without_the_preference(self):
        def checks(app, editor):
            app._background_enabled = lambda: False
            app.close_editor(editor)

        self.assertTrue(run_app(checks, real_quit=True))

    @require_gtk
    def test_the_real_application_stays_running_in_the_background(self):
        state = {}

        def checks(app, editor):
            self.prepare(app, True)
            app.close_editor(editor)
            GLib.timeout_add(600, lambda: state.setdefault(
                "still", app._held) and False)

        # The safety timer has to end it: nothing else will.
        self.assertFalse(run_app(checks, real_quit=True))
        self.assertTrue(state["still"])


@unittest.skipUnless(os.environ.get("WEBSTUDIO_GTK_TESTS") == "1",
                     "opt-in GTK test")
class PreferencesPageTest(unittest.TestCase):
    @require_gtk
    def test_the_page_has_a_switch_that_saves_at_once(self):
        from webstudio.settings.ui.forms.browser_profile import (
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
        row.set_active(False)
        self.assertFalse(saved[-1]["run_in_background"])
        self.assertEqual(dialog.background_group.get_title(), "Background")


class ShortcutTest(unittest.TestCase):
    def test_quit_is_a_shortcut_with_a_handler(self):
        from webstudio.app.shortcut_registry import BY_ID
        from webstudio.ui.shell import shortcut_actions

        self.assertEqual(BY_ID["quit"].accels, ("<Control>q",))
        self.assertIn("quit", shortcut_actions.HANDLERS)

    def test_the_handler_asks_the_application(self):
        from webstudio.ui.shell import shortcut_actions

        told = []
        window = SimpleNamespace(get_application=lambda: SimpleNamespace(
            quit_completely=lambda: told.append(True)))
        self.assertTrue(shortcut_actions.quit_app(window))
        self.assertEqual(told, [True])
        bare = SimpleNamespace(get_application=lambda: SimpleNamespace())
        self.assertFalse(shortcut_actions.quit_app(bare))


if __name__ == "__main__":
    unittest.main()
