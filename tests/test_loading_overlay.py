# -*- coding: utf-8 -*-
"""UX-04: a loading overlay for project opens."""

import ast
import threading
import unittest

from tests.support import REPO_ROOT, require_gtk
from webstudio.app.loading import BackgroundRead


class BackgroundReadTest(unittest.TestCase):
    def test_read_runs_off_main_thread(self):
        main_thread = threading.get_ident()
        seen = {}

        def worker():
            seen["thread"] = threading.get_ident()
            return "loaded"

        result = {}
        BackgroundRead(
            worker, on_done=lambda value: result.setdefault("value", value)
        ).run()

        self.assertEqual(result.get("value"), "loaded")
        self.assertNotEqual(seen.get("thread"), main_thread)

    def test_session_uses_the_worker_path(self):
        source = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                  "session.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        loader = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and node.name == "load_project_from_path")
        direct_calls = [
            node for node in ast.walk(loader)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "read_state_file"
        ]
        self.assertEqual(direct_calls, [])
        self.assertIn("BackgroundRead", source)


@require_gtk
class LoadingOverlayTest(unittest.TestCase):
    def _window(self, read_result):
        from gi.repository import Gtk
        from webstudio.ui.shell import session as session_module

        class FakeWindow(session_module.WindowSessionMixin):
            def __init__(self):
                self.default_variables = {}
                self.default_project_config = {}
                self.state_file_path = None
                self.loading_layer = Gtk.Box()
                self.loading_label = Gtk.Label()
                self.loading_spinner = Gtk.Spinner()
                self.loading_layer.set_visible(False)
                self.errors = []
                self.adopted = 0

            def _show_error_dialog(self, heading, body, transient_for=None):
                self.errors.append((heading, body))

            def _adopt_project(self, *args, **kwargs):
                self.adopted += 1
                self.visible_during_adopt = (
                    self.loading_layer.get_visible())

        return FakeWindow()

    def _patch_reader(self, reader):
        from unittest import mock

        from webstudio.ui.shell import session as session_module

        return mock.patch.object(
            session_module, "read_state_file", side_effect=reader)

    def test_overlay_visible_during_open(self):
        window = self._window(None)
        observed = {}

        def reader(*_args, **_kwargs):
            observed["visible"] = window.loading_layer.get_visible()
            return ([], {}, {}, False, [], None, None, [], [], None,
                    False, "", {})

        with self._patch_reader(reader):
            self.assertTrue(window.load_project_from_path("/tmp/x.webstudio"))

        self.assertTrue(observed.get("visible"))

    def test_overlay_hidden_after_success(self):
        window = self._window(None)

        def reader(*_args, **_kwargs):
            return ([], {}, {}, False, [], None, None, [], [], None,
                    False, "", {})

        with self._patch_reader(reader):
            window.load_project_from_path("/tmp/x.webstudio")

        self.assertFalse(window.loading_layer.get_visible())

    def test_overlay_hidden_after_error(self):
        window = self._window(None)

        def reader(*_args, **_kwargs):
            raise ValueError("damaged archive")

        with self._patch_reader(reader):
            self.assertFalse(window.load_project_from_path("/tmp/x.webstudio"))

        self.assertFalse(window.loading_layer.get_visible())
        self.assertTrue(window.errors)

    def test_missing_file_is_not_adopted(self):
        window = self._window(None)

        self.assertFalse(window.load_project_from_path("/tmp/not-a-project"))

        self.assertEqual(window.adopted, 0)
        self.assertTrue(window.errors)
        self.assertIn("Could Not Open Project", window.errors[0][0])


if __name__ == "__main__":
    unittest.main()
