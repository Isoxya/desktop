# -*- coding: utf-8 -*-
"""Backend selection and embedded-runtime detection stay GTK-free."""

import os
import sys
import tempfile
import unittest
from unittest import mock

from tests.support import PACKAGE_ROOT, imports_prefix, module_level_imports
from webstudio.browser import backends
from webstudio.browser.chromium import environment, runtime
from webstudio.platform import capabilities


def _touch(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(b"")


class BackendImportTest(unittest.TestCase):
    def test_backend_modules_do_not_import_gtk(self):
        paths = (
            PACKAGE_ROOT / "browser" / "backends.py",
            PACKAGE_ROOT / "browser" / "chromium" / "__init__.py",
            PACKAGE_ROOT / "browser" / "chromium" / "runtime.py",
            PACKAGE_ROOT / "browser" / "chromium" / "environment.py",
            PACKAGE_ROOT / "browser" / "chromium" / "events.py",
            PACKAGE_ROOT / "browser" / "chromium" / "loader.py",
            PACKAGE_ROOT / "browser" / "chromium" / "com.py",
            PACKAGE_ROOT / "browser" / "chromium" / "controller.py",
            PACKAGE_ROOT / "browser" / "chromium" / "cdp.py",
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

    def test_windows_reports_a_missing_runtime(self):
        caps = mock.Mock(IS_WINDOWS=True, IS_LINUX=False)
        with mock.patch.object(backends, "_capabilities", return_value=caps), \
                mock.patch(
                    "webstudio.browser.chromium.binding_available",
                    return_value=False), \
                mock.patch(
                    "webstudio.browser.chromium.runtime.find_runtime",
                    return_value=None):
            info = backends.webview2_info()
        self.assertEqual(info.name, backends.WEBVIEW2)
        self.assertFalse(info.available)
        self.assertIn("Runtime is not installed", info.reason)

    def test_windows_reports_a_runtime_without_the_host(self):
        caps = mock.Mock(IS_WINDOWS=True, IS_LINUX=False)
        installed = runtime.WebView2Runtime(
            "123.0.1.2", r"C:\Program Files (x86)\EdgeWebView\Application\123")
        with mock.patch.object(backends, "_capabilities", return_value=caps), \
                mock.patch(
                    "webstudio.browser.chromium.binding_available",
                    return_value=False), \
                mock.patch(
                    "webstudio.browser.chromium.runtime.find_runtime",
                    return_value=installed):
            info = backends.webview2_info()
        self.assertFalse(info.available)
        self.assertIn("host is not available", info.reason)
        self.assertEqual(info.runtime_version, "123.0.1.2")

    def test_windows_reports_an_available_backend(self):
        caps = mock.Mock(IS_WINDOWS=True, IS_LINUX=False)
        installed = runtime.WebView2Runtime(
            "123.0.1.2", r"C:\Program Files (x86)\EdgeWebView\Application\123")
        with mock.patch.object(backends, "_capabilities", return_value=caps), \
                mock.patch(
                    "webstudio.browser.chromium.binding_available",
                    return_value=True), \
                mock.patch(
                    "webstudio.browser.chromium.runtime.find_runtime",
                    return_value=installed):
            info = backends.webview2_info()
        self.assertTrue(info.available)
        self.assertEqual(info.runtime_path, installed.client_path)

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
                    "webstudio.browser.cef2gtk.native.find_runtime",
                    return_value=None):
            info = backends.cef2gtk_info()
        self.assertEqual(info.name, backends.CEF2GTK)
        self.assertFalse(info.available)
        self.assertIn("CEF off-screen runtime", info.reason)

    def test_windows_reports_an_available_cef_runtime(self):
        caps = mock.Mock(IS_WINDOWS=True, IS_LINUX=False)
        with mock.patch.object(backends, "_capabilities", return_value=caps), \
                mock.patch(
                    "webstudio.browser.cef2gtk.native.find_runtime",
                    return_value=r"C:\WebStudio\cef2gtk\runtime"):
            info = backends.cef2gtk_info()
        self.assertEqual(info.name, backends.CEF2GTK)
        self.assertTrue(info.available)
        self.assertEqual(info.runtime_version, "CEF 134")
        self.assertEqual(
            info.runtime_path, r"C:\WebStudio\cef2gtk\runtime")

    def test_unavailable_messages_name_the_platform_fix(self):
        webkit = backends.BackendInfo(
            backends.WEBKIT, "WebKitGTK", False, "missing")
        self.assertIn("python3-webkit6", backends.unavailable_message(webkit))
        cef = backends.BackendInfo(
            backends.CEF2GTK, "CEF (GTK off-screen)", False, "missing")
        self.assertIn("CEF off-screen browser runtime",
                      backends.unavailable_message(cef))
        webview2 = backends.BackendInfo(
            backends.WEBVIEW2, "WebView2", False, "missing")
        self.assertIn("WebView2 is not available",
                      backends.unavailable_message(webview2))
        none = backends.none_info("nothing here")
        self.assertEqual(backends.unavailable_message(none), "nothing here")


class BindingTest(unittest.TestCase):
    def test_binding_requires_the_loader(self):
        from webstudio.browser import chromium

        with mock.patch.object(chromium, "BINDING_AVAILABLE", True), \
                mock.patch.object(
                    chromium, "loader_available", return_value=False):
            self.assertFalse(chromium.binding_available())
        with mock.patch.object(chromium, "BINDING_AVAILABLE", True), \
                mock.patch.object(
                    chromium, "loader_available", return_value=True):
            self.assertTrue(chromium.binding_available())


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

    def test_legacy_webview2_probe_does_not_select_a_backend(self):
        with mock.patch.object(capabilities, "IS_WINDOWS", True), \
                mock.patch.object(
                    capabilities, "webkit_available", return_value=False), \
                mock.patch.object(
                    capabilities, "cef2gtk_available", return_value=False), \
                mock.patch.object(
                    capabilities, "webview2_runtime_available",
                    return_value=True), \
                mock.patch.object(
                    capabilities, "webview2_binding_available",
                    return_value=False):
            self.assertFalse(capabilities.webview2_available())
            self.assertEqual(capabilities.browser_backend(), "none")
        with mock.patch.object(capabilities, "IS_WINDOWS", True), \
                mock.patch.object(
                    capabilities, "webkit_available", return_value=False), \
                mock.patch.object(
                    capabilities, "cef2gtk_available", return_value=False), \
                mock.patch.object(
                    capabilities, "webview2_runtime_available",
                    return_value=True), \
                mock.patch.object(
                    capabilities, "webview2_binding_available",
                    return_value=True):
            self.assertTrue(capabilities.webview2_available())
            self.assertEqual(capabilities.browser_backend(), "none")
            self.assertFalse(capabilities.browser_available())


class RuntimeTest(unittest.TestCase):
    def test_non_windows_has_no_runtime(self):
        with mock.patch.object(runtime, "IS_WINDOWS", False):
            self.assertIsNone(runtime.find_runtime())
            self.assertFalse(runtime.runtime_available())

    def test_version_keys_sort_numerically(self):
        self.assertLess(
            runtime._version_key("1.2.9"), runtime._version_key("1.2.10"))

    def test_runtime_from_a_version_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            _touch(os.path.join(tmp, "msedgewebview2.exe"))
            found = runtime._runtime_from_folder(tmp, "1.2.3")
        self.assertEqual(found.version, "1.2.3")
        self.assertEqual(found.client_path, os.path.abspath(tmp))

    def test_runtime_from_a_parent_folder_picks_the_newest(self):
        with tempfile.TemporaryDirectory() as tmp:
            for version in ("1.2.9", "1.2.10"):
                _touch(os.path.join(
                    tmp, version, "msedgewebview2.exe"))
            found = runtime._runtime_from_folder(tmp)
        self.assertEqual(found.version, "1.2.10")

    def test_environment_override_is_used_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            _touch(os.path.join(tmp, "msedgewebview2.exe"))
            with mock.patch.dict(
                    os.environ,
                    {runtime.ENV_BROWSER_FOLDER: tmp}, clear=False):
                found = runtime._from_env()
        self.assertEqual(found.client_path, os.path.abspath(tmp))

    def test_client_folder_can_be_per_user(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(
                tmp, "Microsoft", "EdgeWebView", "Application", "1.2.3")
            _touch(os.path.join(folder, "msedgewebview2.exe"))
            environment = {
                "ProgramFiles(x86)": "",
                "ProgramFiles": "",
                "LOCALAPPDATA": tmp,
                "APPDATA": "",
            }
            with mock.patch.dict(os.environ, environment, clear=False):
                self.assertEqual(runtime._client_folder("1.2.3"), folder)

    def test_filesystem_fallback_checks_per_user_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(
                tmp, "Microsoft", "EdgeWebView", "Application", "1.2.3")
            _touch(os.path.join(folder, "msedgewebview2.exe"))
            environment = {
                "ProgramFiles(x86)": "",
                "ProgramFiles": "",
                "LOCALAPPDATA": tmp,
                "APPDATA": "",
            }
            with mock.patch.dict(os.environ, environment, clear=False):
                found = runtime._from_filesystem()
        self.assertIsNotNone(found)
        self.assertEqual(found.client_path, folder)

    def test_find_runtime_prefers_the_environment_override(self):
        found = runtime.WebView2Runtime("9.9.9", r"C:\runtime")
        with mock.patch.object(runtime, "IS_WINDOWS", True), \
                mock.patch.object(
                    runtime, "_from_env", return_value=found), \
                mock.patch.object(runtime, "_from_registry") as registry, \
                mock.patch.object(runtime, "_from_filesystem") as filesystem:
            self.assertIs(runtime.find_runtime(), found)
        registry.assert_not_called()
        filesystem.assert_not_called()


class WindowsImportTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows-only import smoke")
    def test_builtin_and_headless_import_without_webkit(self):
        from webstudio.browser import builtin, headless
        self.assertFalse(builtin.HAS_WEBKIT)
        self.assertFalse(headless.HAS_WEBKIT)

    @unittest.skipUnless(sys.platform == "win32", "Windows-only import smoke")
    def test_windows_selects_cef2gtk_without_a_runtime(self):
        with mock.patch(
                "webstudio.browser.cef2gtk.native.find_runtime",
                return_value=None):
            info = backends.select_backend()
        self.assertEqual(info.name, backends.CEF2GTK)
        self.assertFalse(info.available)

    @unittest.skipUnless(sys.platform == "win32", "Windows-only import smoke")
    def test_headless_window_starts_without_a_browser_backend(self):
        from webstudio.browser.headless import HeadlessWindow
        window = HeadlessWindow()
        try:
            with mock.patch(
                    "webstudio.browser.cef2gtk.native.find_runtime",
                    return_value=None):
                window.start()
            self.assertIsNone(window.web_view)
        finally:
            window.stop()

    @unittest.skipUnless(sys.platform == "win32", "Windows-only import smoke")
    def test_start_driver_reports_the_missing_backend(self):
        from webstudio.actions.runtime.browser import start_driver
        parent = type("Window", (), {
            "stop_requested": False,
            "active_driver": None,
            "run_id": "",
        })()
        with mock.patch(
                "webstudio.browser.cef2gtk.native.find_runtime",
                return_value=None):
            with self.assertRaises(RuntimeError) as caught:
                start_driver(parent, None)
        self.assertIn("CEF off-screen browser runtime", str(caught.exception))


class EnvironmentTest(unittest.TestCase):
    def test_user_data_folder_can_be_overridden(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(
                    os.environ,
                    {environment.ENV_DATA_DIR: tmp}, clear=False):
                self.assertEqual(
                    environment.user_data_folder(), os.path.abspath(tmp))

    def test_default_user_data_folder_is_under_localappdata(self):
        local = os.path.join(os.path.expanduser("~"), "AppData", "Local")
        with mock.patch.dict(
                os.environ,
                {environment.ENV_DATA_DIR: "", "LOCALAPPDATA": local},
                clear=False):
            self.assertEqual(
                environment.user_data_folder(),
                os.path.join(local, "WebStudio", "WebView2"))

    def test_named_profile_options(self):
        options = environment.environment_options("Work")
        self.assertEqual(options.profile_name, "Work")
        self.assertFalse(options.is_in_private_mode_enabled)
        self.assertEqual(options.additional_browser_arguments, "")

    def test_incognito_uses_private_mode(self):
        options = environment.environment_options("Incognito")
        self.assertEqual(options.profile_name, "Default")
        self.assertTrue(options.is_in_private_mode_enabled)
        self.assertEqual(options.additional_browser_arguments, "--incognito")

    def test_profile_names_are_sanitized(self):
        self.assertEqual(environment.profile_name("a/b"), "a b")


if __name__ == "__main__":
    unittest.main()
