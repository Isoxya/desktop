# -*- coding: utf-8 -*-
"""Configured project resolution drives the browser viewport and runs."""

import unittest

from isoxya.ui.browser.viewport import BrowserViewportMixin
from tests.support import REPO_ROOT


class _Frame:
    def __init__(self):
        self.ratio = None

    def set_ratio(self, ratio):
        self.ratio = ratio


class _Button:
    def __init__(self):
        self.active = False
        self.tooltip = ""

    def get_active(self):
        return self.active

    def set_active(self, active):
        self.active = bool(active)

    def set_tooltip_text(self, text):
        self.tooltip = text


class _View:
    def __init__(self, kind):
        self.kind = kind
        self.fixed = []
        self.zoom = []
        if kind == "cef":
            self.set_fixed_viewport = self._set_fixed
        else:
            self.set_zoom_level = self._set_zoom

    def _set_fixed(self, width, height):
        self.fixed.append((width, height))

    def _set_zoom(self, level):
        self.zoom.append(level)


class _Page:
    def __init__(self, child):
        self.child = child

    def get_child(self):
        return self.child


class _TabView:
    def __init__(self, children, width, height):
        self.pages = [_Page(child) for child in children]
        self.width = width
        self.height = height

    def get_n_pages(self):
        return len(self.pages)

    def get_nth_page(self, index):
        return self.pages[index]

    def get_width(self):
        return self.width

    def get_height(self):
        return self.height


class _Host(BrowserViewportMixin):
    def __init__(self, config, width=640, height=360):
        self.webdriver_config = config
        self.browser_viewport_frame = _Frame()
        self.browser_viewport_btn = _Button()
        self.cef_view = _View("cef")
        self.webkit_view = _View("webkit")
        self.browser_tab_view = _TabView(
            [self.cef_view, self.webkit_view], width, height)
        self.browser_viewport_mode = self.VIEWPORT_PANEL
        self._browser_viewport_scale_value = None
        self._browser_viewport_tick_id = None
        self.coordinate_picker_active = False
        self.frame_used = False
        self.logged = []

    def _set_browser_viewport_child(self, use_frame):
        self.frame_used = bool(use_frame)

    def _start_browser_viewport_tick(self):
        pass

    def _stop_browser_viewport_tick(self):
        pass

    def log_browser_message(self, message):
        self.logged.append(str(message))


class ConfiguredBrowserViewportTest(unittest.TestCase):
    def test_fixed_mode_uses_the_configured_resolution(self):
        host = _Host({"project_resolution": "1280x800"})
        host._apply_browser_viewport_mode("fixed")

        self.assertTrue(host.frame_used)
        self.assertAlmostEqual(host.browser_viewport_frame.ratio, 1280 / 800)
        self.assertEqual(host.cef_view.fixed, [(1280, 800)])
        # 640x360 shrunken into a 1280x800 logical viewport.
        self.assertAlmostEqual(host.webkit_view.zoom[-1], min(
            640 / 1280, 360 / 800))
        self.assertIn(
            "Browser Viewport: 1280 × 800, scaled to fit",
            host.browser_viewport_btn.tooltip)

    def test_resolution_change_updates_frame_fixed_views_and_zoom(self):
        host = _Host({"project_resolution": "1280x800"})
        host._apply_browser_viewport_mode("fixed")
        host.webdriver_config["project_resolution"] = "1920x1080"
        host._apply_browser_viewport_resolution()

        self.assertAlmostEqual(
            host.browser_viewport_frame.ratio, 1920 / 1080)
        self.assertEqual(host.cef_view.fixed[-1], (1920, 1080))
        self.assertAlmostEqual(host.webkit_view.zoom[-1], min(
            640 / 1920, 360 / 1080))
        self.assertIn(
            "Browser Viewport: 1920 × 1080, scaled to fit",
            host.browser_viewport_btn.tooltip)

    def test_panel_mode_releases_the_fixed_viewport(self):
        host = _Host({"project_resolution": "1280x800"})
        host._apply_browser_viewport_mode("fixed")
        host._apply_browser_viewport_mode("panel")

        self.assertFalse(host.frame_used)
        self.assertEqual(host.cef_view.fixed[-1], (None, None))
        self.assertEqual(host.webkit_view.zoom[-1], 1.0)
        self.assertIn("Click to force a 1280 × 800 viewport",
                      host.browser_viewport_btn.tooltip)

    def test_separate_subflow_uses_its_own_resolution_in_the_editor(self):
        host = _Host({"project_resolution": "1280x800"})
        host.editing_subflow = lambda: True
        host.subflow_tab_mode = "separate"
        host.subflow_resolution = "1440x900"
        host._apply_browser_viewport_mode("fixed")

        self.assertAlmostEqual(host.browser_viewport_frame.ratio, 1440 / 900)
        self.assertEqual(host.cef_view.fixed, [(1440, 900)])
        self.assertIn(
            "Browser Viewport: 1440 × 900, scaled to fit",
            host.browser_viewport_btn.tooltip)

        host.subflow_tab_mode = "same"
        host._apply_browser_viewport_resolution()
        self.assertAlmostEqual(host.browser_viewport_frame.ratio, 1280 / 800)
        self.assertEqual(host.cef_view.fixed[-1], (1280, 800))

    def test_fixed_viewport_log_and_lock_use_the_configured_resolution(self):
        host = _Host({"project_resolution": "1440x900"})
        self.assertTrue(host._force_fixed_browser_viewport("test"))
        self.assertEqual(
            host.logged[-1],
            "Browser viewport: 1440 × 900, scaled to fit (test)")

        host.coordinate_picker_active = True
        host.browser_viewport_btn.set_active(False)
        host.on_browser_viewport_btn_toggled(host.browser_viewport_btn)
        self.assertEqual(
            host.logged[-1],
            "The coordinate picker requires the 1440 × 900 browser viewport. "
            "Turn off the coordinate picker to use the panel's resolution.")
        self.assertTrue(host.browser_viewport_btn.active)


class ProjectResolutionStructureTest(unittest.TestCase):
    def _source(self, relative):
        return (REPO_ROOT / relative).read_text(encoding="utf-8")

    def test_dynamic_viewport_is_wired_through_the_browser_panel(self):
        viewport = self._source("isoxya/ui/browser/viewport.py")
        embedded = self._source("isoxya/ui/browser/embedded.py")
        shell_session = self._source("isoxya/ui/shell/session.py")
        for marker in (
                "def _browser_viewport_resolution",
                "def _apply_browser_viewport_resolution",
                "resolution_label(width, height)",
                "set_fixed_viewport(width, height)"):
            self.assertIn(marker, viewport)
        self.assertIn(
            "viewport_width, viewport_height = (\n"
            "        parent_window._browser_viewport_resolution())",
            embedded)
        self.assertIn(
            "viewport_width / float(viewport_height)", embedded)
        self.assertIn("_apply_browser_viewport_resolution", shell_session)
        self.assertIn("apply_viewport_resolution()", shell_session)

    def test_headless_window_uses_the_configured_resolution(self):
        headless = self._source("isoxya/browser/headless.py")
        run_session = self._source("isoxya/runs/session.py")
        for marker in (
                "project_resolution(source)",
                "def apply_project_resolution",
                "self.window.set_default_size(width, height)",
                'set_fixed = getattr(child, "set_fixed_viewport", None)',
                "host.set_fixed_viewport(width, height)"):
            self.assertIn(marker, headless)
        self.assertIn("apply_resolution(self.config)", run_session)

    def test_viewport_warning_keeps_default_text_and_uses_configured_size(self):
        warning = self._source(
            "isoxya/ui/shell/run_viewport_warning.py")
        self.assertIn(
            'dialog.add_response("fixed", "Use 1024 × 720 and Run")',
            warning)
        self.assertIn(
            "f\"The fixed {label} viewport is currently off.", warning)
        self.assertIn(
            'dialog.add_response("fixed", f"Use {label} and Run")', warning)


if __name__ == "__main__":
    unittest.main()
