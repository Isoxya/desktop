# -*- coding: utf-8 -*-
"""Closing the editor ends the application unless another window is open.
Opt in with WEBSTUDIO_GTK_TESTS=1."""

import os
import time
import unittest

from tests.support import require_gtk


def _spin(milliseconds):
    from gi.repository import GLib

    end = time.monotonic() + milliseconds / 1000
    context = GLib.MainContext.default()
    while time.monotonic() < end:
        while context.pending():
            context.iteration(False)
        time.sleep(0.003)


def run_app(checks, real_quit=False):
    """Run ``checks(app, editor)`` inside the application's own activation, so
    windows are tracked the way they are for real.

    With ``real_quit`` the application's own ``quit`` is left alone, and the
    return value says whether it ended by itself (``True``) or had to be
    stopped by a safety timer (``False``)."""
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Gio, GLib, Gtk
    from webstudio.main import WebStudioApp

    failure = []
    forced = []

    class App(WebStudioApp):
        def __init__(self):
            super().__init__()
            # The real application may be running on this machine.
            self.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
            self.calls = []

        def do_activate(self):
            try:
                editor = Gtk.Window(application=self)
                editor.present()
                self._main_window = editor
                if real_quit:
                    GLib.timeout_add(3000, self._safety)
                else:
                    self.quit = lambda: self.calls.append("quit")
                self.return_to_project_manager = (
                    lambda window: self.calls.append("manager"))
                _spin(100)
                checks(self, editor)
            except BaseException as exc:
                failure.append(exc)
            finally:
                if not real_quit:
                    for window in list(self.get_windows()):
                        window.destroy()
                    Gio.Application.quit(self)

        def _safety(self):
            forced.append(True)
            Gio.Application.quit(self)
            return False

    App().run([])
    if failure:
        raise failure[0]
    return not forced


@unittest.skipUnless(os.environ.get("WEBSTUDIO_GTK_TESTS") == "1",
                     "opt-in GTK test")
class CloseEditorTest(unittest.TestCase):
    @require_gtk
    def test_nothing_else_open_means_the_application_ends(self):
        def checks(app, editor):
            self.assertFalse(app._other_windows_open(editor))
            app.close_editor(editor)
            _spin(200)
            self.assertEqual(app.calls, ["quit"])
            self.assertIsNone(app._main_window)

        run_app(checks)

    @require_gtk
    def test_the_application_really_exits_on_its_own(self):
        closed = []

        def checks(app, editor):
            editor.connect("destroy", lambda _w: closed.append(True))
            app.close_editor(editor)

        self.assertTrue(run_app(checks, real_quit=True))
        self.assertEqual(closed, [True])

    @require_gtk
    def test_what_belongs_to_the_editor_does_not_keep_it_open(self):
        from gi.repository import Gtk

        def checks(app, editor):
            dialog = Gtk.Window(application=app, transient_for=editor)
            dialog.present()
            hidden = Gtk.Window(application=app)
            _spin(100)
            self.assertFalse(hidden.get_visible())
            self.assertFalse(app._other_windows_open(editor))
            app.close_editor(editor)
            _spin(200)
            self.assertEqual(app.calls, ["quit"])

        run_app(checks)

    @require_gtk
    def test_another_window_of_its_own_brings_back_the_manager(self):
        from gi.repository import Gtk

        def checks(app, editor):
            other = Gtk.Window(application=app)
            other.present()
            _spin(100)
            self.assertTrue(app._other_windows_open(editor))
            app.close_editor(editor)
            _spin(200)
            self.assertEqual(app.calls, ["manager"])

        run_app(checks)

    @require_gtk
    def test_an_open_project_manager_counts_even_when_attached(self):
        from gi.repository import Gtk

        def checks(app, editor):
            manager = Gtk.Window(application=app, transient_for=editor)
            manager.present()
            app._project_manager_window = manager
            _spin(100)
            self.assertTrue(app._other_windows_open(editor))
            app.close_editor(editor)
            _spin(200)
            self.assertEqual(app.calls, ["manager"])

        run_app(checks)

    @require_gtk
    def test_a_window_that_is_not_the_current_editor_is_ignored(self):
        from gi.repository import Gtk

        def checks(app, editor):
            stale = Gtk.Window(application=app)
            stale.present()
            app.close_editor(stale)
            _spin(100)
            self.assertEqual(app.calls, [])

        run_app(checks)

    def test_the_editor_asks_the_application_to_close_it(self):
        from types import SimpleNamespace
        from webstudio.ui.shell.session import WindowSessionMixin

        asked = []
        application = SimpleNamespace(
            close_editor=lambda editor: asked.append("close"),
            return_to_project_manager=lambda editor: asked.append("manager"))

        class Editor(WindowSessionMixin):
            def get_application(self):
                return application

            def destroy(self):
                asked.append("destroy")

        Editor()._return_to_project_manager()
        self.assertEqual(asked, ["close"])
        application.close_editor = None
        Editor()._return_to_project_manager()
        self.assertEqual(asked, ["close", "manager"])
        application.return_to_project_manager = None
        Editor()._return_to_project_manager()
        self.assertEqual(asked[-1], "destroy")


if __name__ == "__main__":
    unittest.main()
