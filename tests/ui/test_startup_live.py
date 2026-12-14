# -*- coding: utf-8 -*-
"""Live startup check: the manager appears and the editor pre-warm finishes.

Run with ``ISOXYA_GTK_TESTS=1`` on a desktop session.
"""

import os
import time
import unittest

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib  # noqa: E402

from isoxya.main import IsoxyaApp  # noqa: E402


class _StartupApp(IsoxyaApp):
    """The real application with a test-only D-Bus id."""

    def __init__(self, application_id=(
            "io.github.isoxya.Isoxya.startuptest")):
        Adw.Application.__init__(self, application_id=application_id)
        self._main_window = None
        self._project_manager_window = None
        self.connect("window-added", self._on_window_added)


def _pump_until(predicate, timeout=30.0):
    """Run the default main context until ``predicate`` is true."""
    context = GLib.MainContext.default()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        while context.pending():
            context.iteration(False)
        if predicate():
            return True
        time.sleep(0.005)
    return bool(predicate())


@unittest.skipUnless(
    os.environ.get("ISOXYA_GTK_TESTS") == "1",
    "set ISOXYA_GTK_TESTS=1 where GTK 4 and libadwaita are installed",
)
class StartupLiveTest(unittest.TestCase):
    def test_the_manager_appears_and_the_editor_prewarm_finishes(self):
        app = _StartupApp()
        app.register(None)
        self.addCleanup(app.quit)

        started = time.monotonic()
        app.do_activate()
        context = GLib.MainContext.default()
        deadline = started + 30.0
        while time.monotonic() < deadline:
            while context.pending():
                context.iteration(False)
            if app._main_window is not None:
                break
            time.sleep(0.005)

        manager = app._project_manager_window
        editor = app._main_window
        self.assertIsNotNone(manager)
        self.assertTrue(manager.get_visible())
        self.assertIsNotNone(editor)
        self.assertLess(time.monotonic() - started, 30.0)

        for window in (editor, manager):
            if window is not None:
                try:
                    window.destroy()
                except Exception:
                    pass

    def test_closing_the_editor_returns_to_the_project_manager(self):
        app = _StartupApp(
            "io.github.isoxya.Isoxya.lifecycletest")
        app.register(None)
        self.addCleanup(app.quit)

        app.do_activate()
        self.assertTrue(_pump_until(lambda: app._main_window is not None))
        editor = app._main_window
        editor.present()
        self.assertTrue(_pump_until(editor.get_visible))
        editor.has_unsaved_changes = False

        self.assertTrue(editor.on_close_request(editor))
        self.assertTrue(_pump_until(
            lambda: app._project_manager_window is not None
            and app._project_manager_window.get_visible()
            and app._main_window is not editor))

        manager = app._project_manager_window
        self.assertTrue(manager.get_visible())
        self.assertIsNotNone(app._main_window)
        self.assertFalse(app._main_window.get_visible())

        # The standalone manager can reach Settings on its own.
        self.assertTrue(manager.settings_btn.get_visible())
        manager.settings_btn.emit("clicked")
        self.assertTrue(_pump_until(
            lambda: getattr(app._main_window, "_settings_window", None)
            is not None))
        settings = app._main_window._settings_window
        self.assertTrue(settings.get_visible())
        self.assertIsNone(settings.get_transient_for())
        self.assertFalse(settings.get_modal())
        settings.destroy()

        for window in (app._main_window, manager, editor):
            if window is not None:
                try:
                    window.destroy()
                except Exception:
                    pass


if __name__ == "__main__":
    unittest.main()
