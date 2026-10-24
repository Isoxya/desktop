# -*- coding: utf-8 -*-
"""Phase 6 browser package layout and headless profile API."""

import ast
import os
import tempfile
import unittest
from pathlib import Path

from tests.support import PACKAGE_ROOT, REPO_ROOT


class BrowserStructureTest(unittest.TestCase):
    def test_old_browser_modules_are_gone(self):
        for relative in (
            "webstudio/browser/builtin.py",
            "webstudio/browser/profiles.py",
            "webstudio/browser/driver.py",
            "webstudio/browser/selenium_shims.py",
            "webstudio/browser/embedded.py",
        ):
            self.assertFalse((REPO_ROOT / relative).exists(), relative)

    def test_new_browser_packages_exist(self):
        expected = (
            "webstudio/browser/builtin/__init__.py",
            "webstudio/browser/builtin/common.py",
            "webstudio/browser/builtin/driver.py",
            "webstudio/browser/builtin/element.py",
            "webstudio/browser/builtin/dialogs.py",
            "webstudio/browser/builtin/jobs.py",
            "webstudio/browser/builtin/script.py",
            "webstudio/browser/builtin/uploads.py",
            "webstudio/browser/builtin/downloads.py",
            "webstudio/browser/builtin/cookies.py",
            "webstudio/browser/builtin/screenshot.py",
            "webstudio/browser/builtin/factory.py",
            "webstudio/browser/backends.py",
            "webstudio/browser/chromium/__init__.py",
            "webstudio/browser/chromium/runtime.py",
            "webstudio/browser/chromium/environment.py",
            "webstudio/browser/chromium/events.py",
            "webstudio/browser/chromium/loader.py",
            "webstudio/browser/chromium/com.py",
            "webstudio/browser/chromium/controller.py",
            "webstudio/browser/chromium/cdp.py",
            "webstudio/browser/cef2gtk/__init__.py",
            "webstudio/browser/cef2gtk/host.py",
            "webstudio/browser/cef2gtk/cdp.py",
            "webstudio/browser/cef2gtk/driver.py",
            "webstudio/browser/cef2gtk/factory.py",
            "webstudio/browser/compat.py",
            "webstudio/browser/locators.py",
            "webstudio/browser/profiles/__init__.py",
            "webstudio/browser/profiles/names.py",
            "webstudio/browser/profiles/archive.py",
            "webstudio/browser/profiles/library.py",
            "webstudio/browser/profiles/sync.py",
            "webstudio/browser/ui/embedded.py",
            "webstudio/browser/ui/session.py",
        )
        for relative in expected:
            self.assertTrue((REPO_ROOT / relative).is_file(), relative)

    def test_devtools_button_lives_in_the_browser_status_bar(self):
        panel = (PACKAGE_ROOT / "browser" / "ui" / "panel.py").read_text(
            encoding="utf-8")
        embedded = (PACKAGE_ROOT / "browser" / "ui" / "embedded.py").read_text(
            encoding="utf-8")
        self.assertNotIn('"browser_devtools_btn"', panel)
        self.assertNotIn("browser_devtools_revealer", embedded)
        self.assertIn(
            "parent_window.browser_devtools_btn = Gtk.ToggleButton(", embedded)
        self.assertIn(
            "browser_status_bar.append(parent_window.browser_devtools_btn)",
            embedded)
        self.assertIn(
            "parent_window.browser_devtools_pane = Gtk.Paned(", embedded)
        self.assertIn(
            "parent_window.browser_devtools_pane.set_end_child(",
            embedded)
        self.assertIn(
            "parent_window.browser_devtools_container.set_visible(False)",
            embedded)
        self.assertIn(
            "parent_window.browser_devtools_pane.set_resize_start_child(True)",
            embedded)
        self.assertIn(
            "parent_window.browser_devtools_pane.set_resize_end_child(False)",
            embedded)
        self.assertIn(
            "parent_window.browser_devtools_pane.set_shrink_end_child(False)",
            embedded)
        self.assertIn(
            "parent_window.browser_devtools_container.set_size_request(-1, 200)",
            embedded)

    def test_browser_inspector_is_kept_attached_at_any_window_size(self):
        tabs = (PACKAGE_ROOT / "browser" / "ui" / "tabs.py").read_text(
            encoding="utf-8")
        self.assertIn("def _embed_browser_inspector", tabs)
        self.assertIn('inspector.connect("attach"', tabs)
        self.assertIn('inspector.connect("detach"', tabs)
        self.assertIn('"open-window"', tabs)
        self.assertIn('inspector.connect("closed"', tabs)
        self.assertIn("container.append(view)", tabs)
        self.assertIn("def _sync_browser_devtools_button", tabs)
        self.assertIn("inspector.close()", tabs)

    def test_browser_devtools_pane_is_resizable(self):
        tabs = (PACKAGE_ROOT / "browser" / "ui" / "tabs.py").read_text(
            encoding="utf-8")
        self.assertIn("def _position_browser_devtools_pane", tabs)
        self.assertIn('"notify::position"', tabs)
        self.assertIn("def _on_browser_devtools_pane_moved", tabs)
        self.assertIn("pane.set_position(", tabs)
        self.assertIn("container.set_visible(True)", tabs)
        self.assertIn("minimum = 200", tabs)
        self.assertIn("self._devtools_pane_size = max(200, size)", tabs)

    def test_builtin_driver_is_a_composition_of_mixins(self):
        path = PACKAGE_ROOT / "browser" / "builtin" / "driver.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        cls = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef)
            and node.name == "BuiltinBrowserDriver")
        bases = {ast.unparse(base) for base in cls.bases}
        self.assertEqual(bases, {
            "BuiltinMainLoopMixin", "BuiltinNavigationMixin",
            "BuiltinElementMixin", "BuiltinScreenshotMixin",
            "BuiltinCookieMixin", "BuiltinDownloadMixin",
            "BuiltinUploadMixin", "BuiltinWindowMixin",
        })
        self.assertTrue(any(
            isinstance(node, ast.Assign)
            and any(getattr(t, "id", "") == "IS_BUILTIN" for t in node.targets)
            for node in cls.body))

    def test_profile_package_forwards_mutable_roots(self):
        from webstudio.browser import profiles

        old_data = profiles.DATA_ROOT
        old_library = profiles.LIBRARY_ROOT
        with tempfile.TemporaryDirectory() as tmp:
            profiles.DATA_ROOT = tmp
            profiles.LIBRARY_ROOT = os.path.join(tmp, "library")
            try:
                self.assertEqual(
                    profiles.library_root(), os.path.join(tmp, "library"))
                self.assertEqual(profiles.profile_dirs("Default")[0],
                                 os.path.join(tmp, "Default"))
            finally:
                profiles.DATA_ROOT = old_data
                profiles.LIBRARY_ROOT = old_library

    def test_public_profile_names_are_exported(self):
        from webstudio.browser import profiles

        for name in (
            "DEFAULT_PROFILE", "INCOGNITO_PROFILE", "BUILTIN_TOKEN",
            "ProfileSessionError", "sanitize_profile_name", "is_incognito",
            "browser_token", "token_to_label", "list_library_profiles",
            "list_profile_choices", "create_profile", "import_from_file",
            "import_from_bundle", "export_to_file", "export_to_bundle",
            "duplicate_profile", "rename_profile",
            "delete_profile", "clear_profile_data", "reset_incognito",
            "cleanup_incognito", "mark_dirty", "sync_dirty_profiles",
            "ensure_profile", "library_root", "profile_dirs", "working_root",
            "wsp_path",
        ):
            self.assertTrue(hasattr(profiles, name), name)


if __name__ == "__main__":
    unittest.main()
