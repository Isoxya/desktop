# -*- coding: utf-8 -*-
"""Live startup check: the manager appears and the editor pre-warm finishes.

Run with ``WEBSTUDIO_GTK_TESTS=1`` on a desktop session.
"""

import os
import time
import unittest

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib  # noqa: E402

from webstudio.main import WebStudioApp  # noqa: E402


class _StartupApp(WebStudioApp):
    """The real application with a test-only D-Bus id."""

    def __init__(self):
        Adw.Application.__init__(
            self,
            application_id="com.github.allaeddineomc.webstudio.startuptest")
        self._main_window = None
        self._project_manager_window = None
        self.connect("window-added", self._on_window_added)


@unittest.skipUnless(
    os.environ.get("WEBSTUDIO_GTK_TESTS") == "1",
    "set WEBSTUDIO_GTK_TESTS=1 where GTK 4 and libadwaita are installed",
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


if __name__ == "__main__":
    unittest.main()
