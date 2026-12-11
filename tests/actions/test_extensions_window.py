# -*- coding: utf-8 -*-
"""Extensions in the real editor window.  Opt in with ISOXYA_GTK_TESTS=1."""

import os
import tempfile
import unittest
from unittest import mock

from tests.support import require_gtk
from tests.actions.test_extensions import greet_record, section, write
from tests.graph.test_graph_view import _run_in_window, _spin


@unittest.skipUnless(os.environ.get("ISOXYA_GTK_TESTS") == "1",
                     "opt-in GTK test")
class ExtensionWindowTest(unittest.TestCase):
    @require_gtk
    def test_install_use_disable_and_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            _run_in_window(lambda window: self._checks(window, directory))

    @require_gtk
    def test_the_toggle_is_disabled_during_a_run_and_recovers_from_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            _run_in_window(
                lambda window: self._toggle_checks(window, directory))

    def _toggle_checks(self, window, directory):
        from gi.repository import Gtk

        from isoxya.actions import registry
        from isoxya.extensions.manifest import ExtensionError
        from isoxya.extensions.store import ExtensionStore
        from isoxya.ui.settings.pages.extensions import ExtensionsPage

        store = ExtensionStore(os.path.join(directory, "installed"),
                               os.path.join(directory, "state.json"))
        self.addCleanup(lambda: [registry.unregister_extension(i)
                                 for i in list(store.extensions)])
        page = ExtensionsPage(window, None)
        page.store = store
        page.build_page()
        page.build_bottom_bar()
        extension = page.install_path(write(os.path.join(
            directory, "acme.isy")))
        _spin(300)
        self.assertTrue(extension.enabled)

        def switches():
            found = []

            def walk(widget):
                if isinstance(widget, Gtk.Switch):
                    found.append(widget)
                child = widget.get_first_child()
                while child is not None:
                    walk(child)
                    child = child.get_next_sibling()

            walk(page.page)
            return found

        self.assertEqual(len(switches()), 1)
        window.is_running = True
        try:
            page.refresh()
            self.assertFalse(switches()[0].get_sensitive())
            page._on_toggle(extension, False)
            self.assertTrue(extension.enabled)
        finally:
            window.is_running = False
        page.refresh()
        self.assertTrue(switches()[0].get_sensitive())

        store.set_enabled("acme", False)
        page.refresh()
        page._show_error = mock.Mock()
        with mock.patch.object(
                store, "set_enabled",
                side_effect=ExtensionError("the action name is already used")):
            page._on_toggle(store.extensions["acme"], True)
        self.assertFalse(switches()[0].get_active())
        page._show_error.assert_called_once()

    def _checks(self, window, directory):
        from isoxya.actions import registry
        from isoxya.actions.registry import ACTION_CATALOG, new_action
        from isoxya.actions.tree import ensure_action_ids
        from isoxya.ui.editor.dialogs.action_dialogs import (
            AddActionDialog, EditActionDialog,
        )
        from isoxya.extensions.store import ExtensionStore
        from isoxya.ui.settings.pages.extensions import ExtensionsPage

        store = ExtensionStore(os.path.join(directory, "installed"),
                               os.path.join(directory, "state.json"))
        self.addCleanup(lambda: [registry.unregister_extension(i)
                                 for i in list(store.extensions)])
        page = ExtensionsPage(window, None)
        page.store = store
        page.build_page()
        page.build_bottom_bar()

        # A project that uses an action nobody provides still opens.
        window.actions[:] = [
            {"name": "acme__Greet", "who": "Ann", "times": 2,
             "save_to": "out", "id": "a1"}]
        ensure_action_ids(window.actions)
        window.rebuild_list_box()
        window.show_center_view("graph")
        _spin(500)
        window.graph_view.refresh()
        _spin(300)
        self.assertEqual(list(window.graph_view.level.cards)[1], "a1")
        window.show_center_view("actions")
        _spin(300)

        # Installing makes the action known, and the page lists it.
        path = write(os.path.join(directory, "acme.isy"))
        extension = page.install_path(path)
        _spin(400)
        self.assertEqual(extension.id, "acme")
        self.assertIn("Extensions", ACTION_CATALOG)
        self.assertEqual(len(page._rows), 1)
        self.assertIsNotNone(registry.get_spec("acme__Greet"))
        add = AddActionDialog(parent=window, on_action_selected=lambda: None)
        self.assertIn("Extensions", add.catalog)
        add.close()
        _spin(200)

        # Its settings form comes from the subflow, and saves through the
        # command engine like any action.
        window.active_parent_list = window.actions
        window.active_insert_index = len(window.actions)
        dialog = EditActionDialog(
            parent=window, action_item=new_action("acme__Greet", window),
            is_new=True)
        dialog.present()
        _spin(300)
        line = dialog.command_line()
        self.assertIn("acme__Greet", line)
        before = len(window.actions)
        dialog.on_save_clicked(None)
        _spin(400)
        self.assertEqual(len(window.actions), before + 1)
        self.assertEqual(window.actions[-1]["name"], "acme__Greet")
        self.assertEqual(window.actions[-1]["save_to"], "greet_result")

        # Turning it off makes its rows missing again, without a crash.
        page._on_toggle(extension, False)
        _spin(400)
        self.assertIsNone(registry.get_spec("acme__Greet"))
        window.graph_view.refresh()
        _spin(200)
        page._on_toggle(extension, True)
        _spin(300)
        self.assertIsNotNone(registry.get_spec("acme__Greet"))

        # Publishing writes a file that installs.
        window.local_subflows[:] = [greet_record("Wave")]
        made = os.path.join(directory, "made.isy")
        result = page.publish(made, "My Tools", "1", "", "", [
            window.local_subflows[0]])
        self.assertEqual(result.id, "my_tools")
        self.assertTrue(os.path.isfile(made))
        self.assertEqual(section()["id"], "acme")

        page.refresh()
        page._sync_sensitive()
        store.remove("acme")
        page.refresh()
        self.assertEqual(len(page._rows), 1)


if __name__ == "__main__":
    unittest.main()
