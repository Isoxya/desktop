# -*- coding: utf-8 -*-
"""Desktop file-open arguments reach the editor without a GTK window."""

import sys
import unittest
from unittest.mock import Mock, patch

try:
    from webstudio.main import WebStudioApp
except Exception as _import_error:  # GTK/Gdk is broken on some CI hosts.
    WebStudioApp = None
    _IMPORT_ERROR = _import_error
else:
    _IMPORT_ERROR = None


class _FakeFile:
    def __init__(self, path):
        self.path = path

    def get_path(self):
        return self.path


class _FakeEditor:
    def __init__(self):
        self.opened = []

    def request_open_project(self, path, on_loaded=None):
        self.opened.append((path, on_loaded))


class _FakeApp:
    def __init__(self):
        self.activated = False
        self.editor = _FakeEditor()

    def get_is_active(self):
        return False

    def activate(self):
        self.do_activate()

    def do_activate(self):
        self.activated = True

    def ensure_main_window(self):
        return self.editor

    def _show_main_window(self):
        self.editor.shown = True

    def do_open(self, files, n_files, hint):
        return WebStudioApp.do_open(self, files, n_files, hint)

    def open_paths(self, paths):
        return WebStudioApp.open_paths(self, paths)

    def _open_startup_files(self, paths):
        return WebStudioApp._open_startup_files(self, paths)


@unittest.skipIf(WebStudioApp is None, "GTK/Adwaita is not importable here")
class DesktopOpenTest(unittest.TestCase):
    def test_a_project_file_is_opened_after_activation(self):
        app = _FakeApp()
        scheduled = []
        with patch(
                "webstudio.main.GLib.idle_add",
                side_effect=lambda callback, *args: scheduled.append(
                    (callback, args)) or 0):
            app.do_open([_FakeFile("/tmp/example.webstudio")], 1, "")
        self.assertTrue(app.activated)
        self.assertEqual(len(scheduled), 1)
        callback, args = scheduled[0]
        callback(*args)
        self.assertEqual(app.editor.opened[0][0], "/tmp/example.webstudio")
        self.assertEqual(
            app.editor.opened[0][1].__func__,
            _FakeApp._show_main_window,
        )
        self.assertIs(app.editor.opened[0][1].__self__, app)

    def test_non_file_arguments_are_ignored(self):
        app = _FakeApp()
        with patch("webstudio.main.GLib.idle_add") as idle:
            app.do_open([_FakeFile(None)], 1, "")
        idle.assert_not_called()


@unittest.skipIf(WebStudioApp is None, "GTK/Adwaita is not importable here")
class SecondLaunchTest(unittest.TestCase):
    def test_a_second_launch_forwards_files_without_switches(self):
        from webstudio import main as main_module

        instance = Mock()
        instance.acquire.return_value = False
        with patch(
                "webstudio.platform.single_instance.SingleInstance",
                return_value=instance), patch.object(
                    sys, "argv",
                    ["webstudio", "--gapplication-service",
                     r"C:\projects\demo.webstudio"]):
            self.assertEqual(main_module.main(), 0)
        instance.forward.assert_called_once_with(
            [r"C:\projects\demo.webstudio"])


if __name__ == "__main__":
    unittest.main()
