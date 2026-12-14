# -*- coding: utf-8 -*-
"""Phase 6 browser package layout and headless profile API."""

import ast
import os
import tempfile
import unittest
from pathlib import Path

from isoxya.ui.browser.sidebar_geometry import (
    browser_sidebar_fraction, browser_sidebar_max_width,
    clamp_browser_sidebar_width,
)
from tests.support import PACKAGE_ROOT, REPO_ROOT


class BrowserSidebarGeometryTest(unittest.TestCase):
    def test_browser_width_leaves_room_for_the_content_minimum(self):
        self.assertEqual(
            browser_sidebar_max_width(1200, 470, 520, 1100), 730.0)
        self.assertEqual(
            browser_sidebar_max_width(2000, 470, 520, 1100), 1100.0)
        self.assertEqual(
            browser_sidebar_max_width(900, 790, 520, 1100), 520.0)

    def test_drag_requests_clamp_to_the_available_range(self):
        self.assertEqual(clamp_browser_sidebar_width(800, 730, 520), 730.0)
        self.assertEqual(clamp_browser_sidebar_width(400, 730, 520), 520.0)
        self.assertEqual(clamp_browser_sidebar_width(1000, 1100, 520), 1000.0)

    def test_fraction_stays_inside_the_split_view_property_range(self):
        self.assertAlmostEqual(browser_sidebar_fraction(600, 1500), 0.4)
        self.assertEqual(browser_sidebar_fraction(800, 500), 1.0)
        self.assertEqual(browser_sidebar_fraction(600, 0), 0.0)


class BrowserStructureTest(unittest.TestCase):
    def test_old_browser_modules_are_gone(self):
        for relative in (
            "isoxya/browser/builtin.py",
            "isoxya/browser/profiles.py",
            "isoxya/browser/driver.py",
            "isoxya/browser/selenium_shims.py",
            "isoxya/browser/embedded.py",
        ):
            self.assertFalse((REPO_ROOT / relative).exists(), relative)

    def test_new_browser_packages_exist(self):
        expected = (
            "isoxya/browser/builtin/__init__.py",
            "isoxya/browser/builtin/common.py",
            "isoxya/browser/builtin/driver.py",
            "isoxya/browser/builtin/element.py",
            "isoxya/browser/builtin/dialogs.py",
            "isoxya/browser/builtin/jobs.py",
            "isoxya/browser/builtin/script.py",
            "isoxya/browser/builtin/uploads.py",
            "isoxya/browser/builtin/downloads.py",
            "isoxya/browser/builtin/cookies.py",
            "isoxya/browser/builtin/screenshot.py",
            "isoxya/browser/builtin/factory.py",
            "isoxya/browser/backends.py",
            "isoxya/browser/cdp/__init__.py",
            "isoxya/browser/cdp/errors.py",
            "isoxya/browser/cdp/events.py",
            "isoxya/browser/cef2gtk/__init__.py",
            "isoxya/browser/cef2gtk/host.py",
            "isoxya/browser/cef2gtk/cdp.py",
            "isoxya/browser/cef2gtk/driver.py",
            "isoxya/browser/compat.py",
            "isoxya/browser/locators.py",
            "isoxya/browser/profiles/__init__.py",
            "isoxya/browser/profiles/names.py",
            "isoxya/browser/profiles/archive.py",
            "isoxya/browser/profiles/library.py",
            "isoxya/browser/profiles/sync.py",
            "isoxya/ui/browser/embedded.py",
            "isoxya/ui/browser/session.py",
        )
        for relative in expected:
            self.assertTrue((REPO_ROOT / relative).is_file(), relative)

    def test_devtools_button_lives_in_the_browser_status_bar(self):
        panel = (PACKAGE_ROOT / "ui" / "browser" / "panel.py").read_text(
            encoding="utf-8")
        embedded = (PACKAGE_ROOT / "ui" / "browser" / "embedded.py").read_text(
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
            'parent_window.browser_devtools_pane.add_css_class(\n'
            '        "browser-devtools-pane")', embedded)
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

    def test_browser_viewport_choice_lives_in_the_status_bar(self):
        embedded = (PACKAGE_ROOT / "ui" / "browser" / "embedded.py").read_text(
            encoding="utf-8")
        viewport = (PACKAGE_ROOT / "ui" / "browser" / "viewport.py").read_text(
            encoding="utf-8")
        styles = (PACKAGE_ROOT / "ui" / "shell" / "style_panels.py").read_text(
            encoding="utf-8")
        self.assertIn(
            "browser_viewport_btn = Gtk.ToggleButton(icon_name=Icon.DISPLAY)",
            embedded)
        self.assertIn(
            '"toggled", parent_window.on_browser_viewport_btn_toggled',
            embedded)
        self.assertNotIn("browser_viewport_menu_box", embedded)
        self.assertIn("browser_viewport_frame = Gtk.AspectFrame(", embedded)
        self.assertIn(
            "browser_status_bar.append(parent_window.browser_viewport_btn)",
            embedded)
        self.assertIn("VIEWPORT_WIDTH = 1024", viewport)
        self.assertIn("VIEWPORT_HEIGHT = 720", viewport)
        self.assertIn("fit the browser panel", viewport)
        self.assertIn("Click to force a 1024 × 720 viewport", viewport)
        self.assertIn("button.set_active(fixed)", viewport)
        self.assertIn("set_zoom_level", viewport)
        self.assertIn("set_fixed_viewport", viewport)
        self.assertIn("def _force_fixed_browser_viewport", viewport)
        self.assertIn('browser_viewport_mode"] = mode', viewport)
        self.assertNotIn(".browser-viewport-bars", styles)
        self.assertIn(
            'browser_viewport_host.add_css_class("browser-viewport-host")',
            embedded)

    def test_browser_viewport_has_rounded_corners_and_a_subtle_shadow(self):
        embedded = (PACKAGE_ROOT / "ui" / "browser" / "embedded.py").read_text(
            encoding="utf-8")
        styles = (PACKAGE_ROOT / "ui" / "shell" / "style_panels.py").read_text(
            encoding="utf-8")
        self.assertIn(
            'browser_page_overlay.add_css_class("browser-viewport")',
            embedded)
        self.assertIn(
            "browser_page_overlay.set_overflow(Gtk.Overflow.HIDDEN)", embedded)
        self.assertIn(
            "parent_window.browser_devtools_container.set_overflow(\n"
            "        Gtk.Overflow.HIDDEN)", embedded)
        selector = (
            ".browser-viewport-host,\n"
            "            .browser-devtools {")
        self.assertIn(selector, styles)
        host_rule = styles.split(selector, 1)[1].split("}", 1)[0]
        self.assertIn("margin: 8px;", host_rule)
        surface_selector = (
            ".browser-viewport,\n"
            "            .browser-devtools {")
        self.assertIn(surface_selector, styles)
        rule = styles.split(surface_selector, 1)[1].split("}", 1)[0]
        self.assertIn("border-radius: 10px;", rule)
        self.assertIn("box-shadow:", rule)
        divider = styles.split(
            ".browser-devtools-pane > separator {", 1)[1].split("}", 1)[0]
        self.assertIn("background-color: transparent;", divider)
        self.assertIn("border: none;", divider)

    def test_browser_controls_are_a_vertical_rail_on_the_right(self):
        embedded = (PACKAGE_ROOT / "ui" / "browser" / "embedded.py").read_text(
            encoding="utf-8")
        panel = (PACKAGE_ROOT / "ui" / "browser" / "panel.py").read_text(
            encoding="utf-8")
        styles = (PACKAGE_ROOT / "ui" / "shell" / "style_panels.py").read_text(
            encoding="utf-8")
        self.assertIn(
            "body = Gtk.Box("
            "orientation=Gtk.Orientation.HORIZONTAL, spacing=0)",
            embedded)
        self.assertIn(
            "browser_status_bar = Gtk.Box("
            "orientation=Gtk.Orientation.VERTICAL, spacing=8)",
            embedded)
        self.assertIn(
            'browser_status_bar.add_css_class("browser-chrome")', embedded)
        self.assertIn(
            'browser_status_bar.add_css_class("browser-status-bar")',
            embedded)
        self.assertIn(
            "browser_status_bar.set_halign(Gtk.Align.END)", embedded)
        self.assertIn('header_bar.add_css_class("browser-chrome")', panel)
        for group in ("record_group", "eyedropper_group", "coordinate_group"):
            self.assertIn(
                f"{group} = Gtk.Box(\n"
                "        orientation=Gtk.Orientation.VERTICAL, spacing=0)",
                embedded)
        self.assertLess(
            embedded.index("body.append(parent_window.browser_devtools_pane)"),
            embedded.index("body.append(browser_status_bar)"))
        self.assertIn("tool_spacer.set_vexpand(True)", embedded)
        self.assertLess(
            embedded.index("browser_status_bar.append(coordinate_group)"),
            embedded.index("browser_status_bar.append(tool_spacer)"))
        self.assertLess(
            embedded.index("browser_status_bar.append(tool_spacer)"),
            embedded.index(
                "browser_status_bar.append("
                "parent_window.browser_viewport_btn)"))
        self.assertEqual(embedded.count('"browser-tool-dropdown"'), 3)
        dropdown_rule = styles.split(
            ".browser-tool-dropdown {", 1)[1].split("}", 1)[0]
        self.assertIn("min-height: 20px;", dropdown_rule)
        rail_rule = styles.split(
            ".browser-status-bar {", 1)[1].split("}", 1)[0]
        self.assertNotIn("border-left", rail_rule)
        sidebar_rule = styles.split(
            ".browser-sidebar {", 1)[1].split("}", 1)[0]
        self.assertNotIn("border-left", sidebar_rule)
        chrome_rule = styles.split(".browser-chrome {", 1)[1].split("}", 1)[0]
        self.assertIn("background-color: transparent;", chrome_rule)
        self.assertNotIn(".browser-chrome:backdrop", styles)

    def test_browser_panel_can_be_resized_without_changing_convergence(self):
        panel = (PACKAGE_ROOT / "ui" / "browser" / "panel.py").read_text(
            encoding="utf-8")
        sidebar = (PACKAGE_ROOT / "ui" / "shell" / "sidebar.py").read_text(
            encoding="utf-8")
        layout = (PACKAGE_ROOT / "ui" / "shell" / "layout.py").read_text(
            encoding="utf-8")
        styles = (PACKAGE_ROOT / "ui" / "shell" / "style_panels.py").read_text(
            encoding="utf-8")
        for marker in (
                "self._browser_sidebar_width = float(",
                "self.browser_resize_handle = Gtk.Box()",
                'add_css_class("browser-resize-handle")',
                'set_cursor_from_name("col-resize")',
                "self.browser_resize_drag = Gtk.GestureDrag()",
                '"drag-begin", self._on_browser_sidebar_resize_begin',
                '"drag-update", self._on_browser_sidebar_resize_update',
                '"drag-end", self._on_browser_sidebar_resize_end',
                '"cancel", self._on_browser_sidebar_resize_cancel',
                "self.browser_resize_preview = Gtk.DrawingArea()",
                'add_css_class("browser-resize-preview")',
                "self.browser_resize_preview.set_can_target(False)",
                "self.browser_resize_preview.set_draw_func(",
                "window_overlay.add_overlay(self.browser_resize_preview)",
                "self.browser_sidebar_overlay = Gtk.Overlay()",
                "self.browser_sidebar_overlay.set_child(self.sidebar_toolbar)",
                "self.browser_sidebar_overlay.add_overlay("
                "self.browser_resize_handle)",
                'self.sidebar_stack.add_named('
                'self.browser_sidebar_overlay, "browser")',
                "def _draw_browser_resize_preview(self, area, cr, width, height):",
                "def _apply_browser_sidebar_width(self):",
                "def _sync_browser_sidebar_resize_handle(self):",
                "browser_sidebar_fraction(target, width)",
        ):
            self.assertIn(marker, panel)
        self.assertIn('getattr(self, "browser_sidebar_overlay"', sidebar)
        self.assertIn("_apply_browser_sidebar_width", layout)
        self.assertIn("_sync_browser_sidebar_resize_handle", layout)
        update = panel.split(
            "def _on_browser_sidebar_resize_update", 1)[1].split(
                "\n    def ", 1)[0]
        self.assertIn("_show_browser_resize_preview", update)
        self.assertNotIn("set_sidebar_width_fraction", update)
        self.assertNotIn("_apply_panel_layout", update)
        self.assertNotIn("set_collapsed", update)
        self.assertNotIn("set_show_sidebar", update)
        end = panel.split(
            "def _on_browser_sidebar_resize_end", 1)[1].split(
                "\n    def ", 1)[0]
        self.assertIn("_apply_browser_sidebar_width", end)
        handle_rule = styles.split(
            ".browser-resize-handle {", 1)[1].split("}", 1)[0]
        self.assertIn("background-color: transparent;", handle_rule)
        self.assertIn(".browser-resize-handle:hover", styles)
        self.assertIn(".browser-resize-preview", styles)
        self.assertNotIn(".browser-resize-handle.dragging", styles)

    def test_browser_inspector_is_kept_attached_at_any_window_size(self):
        devtools = (PACKAGE_ROOT / "ui" / "browser" / "devtools.py"
                    ).read_text(encoding="utf-8")
        self.assertIn("def _embed_browser_inspector", devtools)
        self.assertIn('inspector.connect("attach"', devtools)
        self.assertIn('inspector.connect("detach"', devtools)
        self.assertIn('"open-window"', devtools)
        self.assertIn('inspector.connect("closed"', devtools)
        self.assertIn("container.append(view)", devtools)
        self.assertIn("def _sync_browser_devtools_button", devtools)
        self.assertIn("inspector.close()", devtools)

    def test_browser_devtools_pane_is_resizable(self):
        devtools = (PACKAGE_ROOT / "ui" / "browser" / "devtools.py"
                    ).read_text(encoding="utf-8")
        self.assertIn("def _position_browser_devtools_pane", devtools)
        self.assertIn('"notify::position"', devtools)
        self.assertIn("def _on_browser_devtools_pane_moved", devtools)
        self.assertIn("pane.set_position(", devtools)
        self.assertIn("container.set_visible(True)", devtools)
        self.assertIn("minimum = 200", devtools)
        self.assertIn("self._devtools_pane_size = max(200, size)", devtools)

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
        from isoxya.browser import profiles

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
        from isoxya.browser import profiles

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
