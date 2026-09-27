# -*- coding: utf-8 -*-
"""GTK checks for the permanent Incognito row; gated by WEBSTUDIO_GTK_TESTS."""

import os
import tempfile
import unittest

from webstudio.browser import profiles

_HAS_GTK = True
try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")

    from gi.repository import Adw, GLib, Gtk  # noqa: E402

    from webstudio.browser.ui.profile_manager import (  # noqa: E402
        ProfileManagerDialog,
    )
except Exception:  # pragma: no cover - only on machines without GTK
    _HAS_GTK = False
    Adw = GLib = Gtk = None
    ProfileManagerDialog = None


@unittest.skipUnless(
    os.environ.get("WEBSTUDIO_GTK_TESTS") == "1" and _HAS_GTK,
    "set WEBSTUDIO_GTK_TESTS=1 where GTK 4 and libadwaita are installed",
)
class IncognitoProfileManagerLiveTest(unittest.TestCase):
    def setUp(self):
        Adw.init()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._old_data = profiles.DATA_ROOT
        self._old_cache = profiles.CACHE_ROOT
        self._old_library = profiles.LIBRARY_ROOT
        profiles.DATA_ROOT = os.path.join(self._tmp.name, "data")
        profiles.CACHE_ROOT = os.path.join(self._tmp.name, "cache")
        profiles.LIBRARY_ROOT = os.path.join(self._tmp.name, "library")
        for path in (profiles.DATA_ROOT, profiles.CACHE_ROOT,
                     profiles.LIBRARY_ROOT):
            os.makedirs(path, exist_ok=True)
        profiles.reset_incognito()
        self.addCleanup(self._restore)

    def _restore(self):
        profiles.cleanup_incognito()
        profiles.DATA_ROOT = self._old_data
        profiles.CACHE_ROOT = self._old_cache
        profiles.LIBRARY_ROOT = self._old_library

    def _rows(self, dialog):
        rows = []
        child = dialog.profile_list.get_first_child()
        while child is not None:
            rows.append(child)
            child = child.get_next_sibling()
        return rows

    def _settle(self):
        context = GLib.MainContext.default()
        for _ in range(50):
            while context.pending():
                context.iteration(False)

    def _find_image(self, widget):
        if isinstance(widget, Gtk.Image):
            return widget
        child = widget.get_first_child()
        while child is not None:
            found = self._find_image(child)
            if found is not None:
                return found
            child = child.get_next_sibling()
        return None

    def test_incognito_is_a_locked_row_with_no_actions(self):
        dialog = ProfileManagerDialog(None)
        self.addCleanup(dialog.destroy)

        rows = self._rows(dialog)
        self.assertEqual([getattr(row, "_ws_name", None) for row in rows],
                         ["Incognito"])
        row = rows[0]
        self.assertTrue(getattr(row, "_ws_ephemeral", False))
        self.assertEqual(
            row.get_subtitle(),
            "Temporary · cleared on session, run start and run end")
        self.assertIsNone(getattr(row, "_ws_menu_btn", None))
        self.assertEqual(dialog.selected_record(),
                         {"name": "Incognito", "token": profiles.BUILTIN_TOKEN,
                          "ephemeral": True})
        for button in (dialog.btn_rename, dialog.btn_duplicate,
                       dialog.btn_export, dialog.btn_delete, dialog.btn_clear):
            self.assertFalse(button.get_sensitive())

        # Even if a caller drives the hidden proxy buttons, the row is
        # protected: no rename/duplicate/export/clear/delete may run.
        dialog.on_rename_clicked(None)
        dialog.on_duplicate_clicked(None)
        dialog.on_export_clicked(None)
        dialog.on_clear_clicked(None)
        dialog.on_delete_clicked(None)
        data_dir, _cache_dir = profiles.profile_dirs("Incognito")
        self.assertTrue(os.path.isdir(data_dir))

    def test_profile_manager_creates_a_new_profile(self):
        dialog = ProfileManagerDialog(None)
        self.addCleanup(dialog.destroy)

        dialog._create_profile("Buyer")
        rows = self._rows(dialog)
        names = [getattr(row, "_ws_name", None) for row in rows]
        self.assertIn("Buyer", names)
        self.assertEqual(dialog.selected_record()["name"], "Buyer")

    def test_real_profiles_keep_their_menu_next_to_incognito(self):
        profiles.create_profile("Seller", profiles.BUILTIN_TOKEN)
        dialog = ProfileManagerDialog(None)
        self.addCleanup(dialog.destroy)

        rows = self._rows(dialog)
        by_name = {getattr(row, "_ws_name", None): row for row in rows}
        self.assertEqual(
            [getattr(row, "_ws_name", None) for row in rows],
            ["Incognito", "Seller"])
        self.assertIn("Incognito", by_name)
        self.assertIn("Seller", by_name)
        self.assertIsNone(by_name["Incognito"]._ws_menu_btn)
        self.assertIsNotNone(by_name["Seller"]._ws_menu_btn)
        # A real profile is selected first so its actions are usable.
        self.assertEqual(dialog.selected_record()["name"], "Seller")

        # The padlock occupies the menu button's column exactly, both
        # horizontally and on the same vertical centre.
        dialog.present()
        self._settle()
        lock_icon = by_name["Incognito"]._ws_lock_icon
        menu_icon = self._find_image(by_name["Seller"]._ws_menu_btn)
        self.assertIsNotNone(menu_icon)
        lock_bounds = lock_icon.compute_bounds(
            by_name["Incognito"]).out_bounds
        menu_bounds = menu_icon.compute_bounds(by_name["Seller"]).out_bounds
        self.assertAlmostEqual(
            lock_bounds.get_x(), menu_bounds.get_x(), delta=1)
        lock_center = lock_bounds.get_y() + lock_bounds.get_height() / 2
        menu_center = menu_bounds.get_y() + menu_bounds.get_height() / 2
        self.assertAlmostEqual(lock_center, menu_center, delta=1)

        # Selecting the locked row disables the shared action buttons, but a
        # real profile's own menu stays usable without selecting that row.
        dialog.profile_list.select_row(by_name["Incognito"])
        self.assertEqual(dialog.selected_record()["name"], "Incognito")
        self.assertTrue(by_name["Seller"]._ws_items)
        for item in by_name["Seller"]._ws_items.values():
            self.assertTrue(item.get_sensitive())


if __name__ == "__main__":
    unittest.main()
