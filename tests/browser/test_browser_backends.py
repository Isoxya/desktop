# -*- coding: utf-8 -*-
"""Backend selection and embedded-runtime detection stay GTK-free."""

import os
import sys
import tempfile
import unittest
from unittest import mock

from tests.support import PACKAGE_ROOT, imports_prefix, module_level_imports
from isoxya.browser import backends
from isoxya.platform import capabilities


def _touch(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(b"")


class BackendImportTest(unittest.TestCase):
    def test_backend_modules_do_not_import_gtk(self):
        paths = (
            PACKAGE_ROOT / "browser" / "backends.py",
            PACKAGE_ROOT / "browser" / "cdp" / "__init__.py",
            PACKAGE_ROOT / "browser" / "cdp" / "errors.py",
            PACKAGE_ROOT / "browser" / "cdp" / "events.py",
            PACKAGE_ROOT / "browser" / "cef2gtk" / "__init__.py",
        )
        for path in paths:
            names = module_level_imports(path)
            self.assertFalse(imports_prefix(names, "gi"), path)


class BackendSelectionTest(unittest.TestCase):
    def test_linux_selects_webkit_even_when_it_is_missing(self):
        caps = mock.Mock(
            IS_WINDOWS=False, IS_LINUX=True,
            webkit_available=mock.Mock(return_value=False))
        with mock.patch.object(backends, "_capabilities", return_value=caps):
            info = backends.select_backend()
        self.assertEqual(info.name, backends.WEBKIT)
        self.assertFalse(info.available)
        self.assertIn("WebKitGTK", info.reason)

    def test_linux_never_selects_cef(self):
        caps = mock.Mock(
            IS_WINDOWS=False, IS_LINUX=True,
            webkit_available=mock.Mock(return_value=True))
        with mock.patch.object(backends, "_capabilities", return_value=caps):
            info = backends.select_backend()
        self.assertEqual(info.name, backends.WEBKIT)
        self.assertTrue(info.available)

    def test_linux_selects_available_webkit(self):
        caps = mock.Mock(
            IS_WINDOWS=False, IS_LINUX=True,
            webkit_available=mock.Mock(return_value=True))
        with mock.patch.object(backends, "_capabilities", return_value=caps):
            info = backends.select_backend()
        self.assertEqual(info.name, backends.WEBKIT)
        self.assertTrue(info.available)

    def test_linux_cef_is_not_offered(self):
        caps = mock.Mock(IS_WINDOWS=False, IS_LINUX=True)
        with mock.patch.object(backends, "_capabilities", return_value=caps):
            info = backends.cef2gtk_info()
        self.assertEqual(info.name, backends.CEF2GTK)
        self.assertFalse(info.available)
        self.assertIn("only used on Windows", info.reason)

    def test_windows_reports_a_missing_cef_runtime(self):
        caps = mock.Mock(IS_WINDOWS=True, IS_LINUX=False)
        with mock.patch.object(backends, "_capabilities", return_value=caps), \
                mock.patch(
                    "isoxya.browser.cef2gtk.native.find_runtime",
                    return_value=None):
            info = backends.cef2gtk_info()
        self.assertEqual(info.name, backends.CEF2GTK)
        self.assertFalse(info.available)
        self.assertIn("CEF off-screen runtime", info.reason)

    def test_windows_reports_an_available_cef_runtime(self):
        caps = mock.Mock(IS_WINDOWS=True, IS_LINUX=False)
        with mock.patch.object(backends, "_capabilities", return_value=caps), \
                mock.patch(
                    "isoxya.browser.cef2gtk.native.find_runtime",
                    return_value=r"C:\Isoxya\cef2gtk\runtime"):
            info = backends.cef2gtk_info()
        self.assertEqual(info.name, backends.CEF2GTK)
        self.assertTrue(info.available)
        self.assertEqual(info.runtime_version, "CEF 134")
        self.assertEqual(
            info.runtime_path, r"C:\Isoxya\cef2gtk\runtime")

    def test_unavailable_messages_name_the_platform_fix(self):
        webkit = backends.BackendInfo(
            backends.WEBKIT, "WebKitGTK", False, "missing")
        self.assertIn("python3-webkit6", backends.unavailable_message(webkit))
        cef = backends.BackendInfo(
            backends.CEF2GTK, "CEF (GTK off-screen)", False, "missing")
        self.assertIn("CEF off-screen browser runtime",
                      backends.unavailable_message(cef))
        none = backends.none_info("nothing here")
        self.assertEqual(backends.unavailable_message(none), "nothing here")


class CapabilityTest(unittest.TestCase):
    def test_linux_uses_webkit_even_when_cef_is_present(self):
        with mock.patch.object(capabilities, "IS_WINDOWS", False), \
                mock.patch.object(capabilities, "IS_LINUX", True), \
                mock.patch.object(
                    capabilities, "webkit_available", return_value=True), \
                mock.patch.object(
                    capabilities, "cef2gtk_available", return_value=True):
            self.assertEqual(capabilities.browser_backend(), "webkit")

    def test_linux_does_not_fall_back_to_cef_without_webkit(self):
        with mock.patch.object(capabilities, "IS_WINDOWS", False), \
                mock.patch.object(capabilities, "IS_LINUX", True), \
                mock.patch.object(
                    capabilities, "webkit_available", return_value=False), \
                mock.patch.object(
                    capabilities, "cef2gtk_available", return_value=True):
            self.assertEqual(capabilities.browser_backend(), "none")

    def test_windows_prefers_the_cef_backend(self):
        with mock.patch.object(capabilities, "IS_WINDOWS", True), \
                mock.patch.object(
                    capabilities, "webkit_available", return_value=False), \
                mock.patch.object(
                    capabilities, "cef2gtk_available", return_value=True):
            self.assertEqual(capabilities.browser_backend(), "cef2gtk")

class WindowsImportTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows-only import smoke")
    def test_builtin_and_headless_import_without_webkit(self):
        from isoxya.browser import builtin, headless
        self.assertFalse(builtin.HAS_WEBKIT)
        self.assertFalse(headless.HAS_WEBKIT)

    @unittest.skipUnless(sys.platform == "win32", "Windows-only import smoke")
    def test_windows_selects_cef2gtk_without_a_runtime(self):
        with mock.patch(
                "isoxya.browser.cef2gtk.native.find_runtime",
                return_value=None):
            info = backends.select_backend()
        self.assertEqual(info.name, backends.CEF2GTK)
        self.assertFalse(info.available)

    @unittest.skipUnless(sys.platform == "win32", "Windows-only import smoke")
    def test_headless_window_starts_without_a_browser_backend(self):
        from isoxya.browser.headless import HeadlessWindow
        window = HeadlessWindow()
        try:
            with mock.patch(
                    "isoxya.browser.cef2gtk.native.find_runtime",
                    return_value=None):
                window.start()
            self.assertIsNone(window.web_view)
        finally:
            window.stop()

    @unittest.skipUnless(sys.platform == "win32", "Windows-only import smoke")
    def test_start_driver_reports_the_missing_backend(self):
        from isoxya.actions.runtime.browser import start_driver
        parent = type("Window", (), {
            "stop_requested": False,
            "active_driver": None,
            "run_id": "",
        })()
        with mock.patch(
                "isoxya.browser.cef2gtk.native.find_runtime",
                return_value=None):
            with self.assertRaises(RuntimeError) as caught:
                start_driver(parent, None)
        self.assertIn("CEF off-screen browser runtime", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
