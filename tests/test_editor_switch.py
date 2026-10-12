# -*- coding: utf-8 -*-
"""Switching the editor between a project and one of its subflows."""

import importlib
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

def _session_mixin():
    """Import the GTK-bound session mixin without a working GTK stack."""
    gi = types.ModuleType("gi")
    gi.require_version = lambda *_args, **_kwargs: None
    repository = types.ModuleType("gi.repository")
    for name in ("Gtk", "Adw", "GLib", "Gdk", "Gio"):
        setattr(repository, name, mock.MagicMock())
    gi.repository = repository

    settings_window = types.ModuleType("webstudio.settings.ui.window")

    class SettingsWindow:
        pass

    settings_window.SettingsWindow = SettingsWindow

    original = sys.modules.get("webstudio.ui.shell.session")
    sys.modules.pop("webstudio.ui.shell.session", None)
    try:
        with mock.patch.dict(sys.modules, {
                "gi": gi,
                "gi.repository": repository,
                "webstudio.settings.ui.window": settings_window}):
            module = importlib.import_module("webstudio.ui.shell.session")
    finally:
        sys.modules.pop("webstudio.ui.shell.session", None)
        if original is not None:
            sys.modules["webstudio.ui.shell.session"] = original
    return module.WindowSessionMixin


WINDOW_SESSION_MIXIN = _session_mixin()


class _Host(WINDOW_SESSION_MIXIN):
    """Just enough window for the switch methods and ``_adopt_project``."""

    def __init__(self, main_path, subflows):
        self.state_file_path = main_path
        self.subflows = list(subflows)
        self.is_running = False
        self.ai_busy = False
        self._main_project_path = None
        self.editor_context = "project"
        self.active_subflow_id = None
        self.loaded = []
        self.actions = []
        self.variables = {}
        self.webdriver_config = {}
        self.project_locked = False
        self.project_inputs = []
        self.project_outputs = []
        self.subflow_inputs = None
        self.subflow_protected = None
        self.subflow_description = ""
        self.subflow_input_descriptions = {}
        self.ui_preferences = {}
        self._settings_window = None
        self.undo_stack = []
        self.redo_stack = []
        self.collapsed_vars = set()
        self.seen_var_paths = set()
        self.var_filter_text = ""
        self.clipboard_action = None
        self.has_unsaved_changes = False
        self.main_stack = types.SimpleNamespace(
            set_visible_child_name=lambda _name: None)

    def load_project_from_path(self, filepath):
        self.loaded.append(filepath)
        self._adopt_project(filepath, [], {}, {})
        return True

    def open_local_subflow(self, name):
        self.opened = name
        return name == "Add"

    def leave_local_subflow(self):
        self.left = True
        return True

    def set_ai_chat(self, _chat, _run=None):
        pass

    def set_ai_mode(self, _mode, save=True):
        pass

    def _close_run_report(self):
        pass

    def refresh_project_settings(self):
        pass

    def apply_project_lock(self):
        pass

    def rebuild_var_list(self):
        pass

    def rebuild_list_box(self):
        pass

    def _sync_applied_builtin_profile(self):
        pass


class EditorSwitchTest(unittest.TestCase):
    def setUp(self):
        self._directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._directory.cleanup)
        self.root = Path(self._directory.name)
        self.main_path = self.root / "Main.webstudio"
        self.main_path.write_text("{}", encoding="utf-8")

    def _host(self):
        return _Host(str(self.main_path), [
            {"id": "Add", "name": "Add", "local": True},
        ])

    def test_loading_a_project_starts_in_the_project_context(self):
        host = self._host()
        self.assertTrue(host.load_project_from_path(str(self.main_path)))
        self.assertEqual(host.loaded, [str(self.main_path)])
        self.assertEqual(host._main_project_path, str(self.main_path))
        self.assertEqual(host.editor_context, "project")
        self.assertIsNone(host.active_subflow_id)

    def test_switch_to_a_local_subflow_and_back(self):
        host = self._host()
        self.assertTrue(host.switch_to_subflow("Add"))
        self.assertEqual(host.opened, "Add")
        self.assertFalse(host.switch_to_subflow("Missing"))
        self.assertTrue(host.switch_back_to_project())
        self.assertTrue(host.left)

    def test_switch_back_is_refused_while_running(self):
        host = self._host()
        host.is_running = True
        self.assertFalse(host.switch_back_to_project())
        self.assertFalse(hasattr(host, "left"))


if __name__ == "__main__":
    unittest.main()
