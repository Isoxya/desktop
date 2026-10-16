# -*- coding: utf-8 -*-
"""WebView2Loader.dll discovery and function binding."""

import ctypes
import os
import tempfile
import unittest
from unittest import mock

from webstudio.browser.webview2 import loader


def _touch(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(b"")


class _FakeFunction:
    def __init__(self):
        self.argtypes = None
        self.restype = None


class _FakeDLL:
    def __init__(self, names):
        self.names = set(names)
        self.functions = {}

    def __getattr__(self, name):
        if name not in self.names:
            raise AttributeError(name)
        if name not in self.functions:
            self.functions[name] = _FakeFunction()
        return self.functions[name]


class LoaderDiscoveryTest(unittest.TestCase):
    def test_environment_override_is_used_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "WebView2Loader.dll")
            _touch(path)
            with mock.patch.dict(
                    os.environ, {loader.ENV_LOADER_PATH: path}, clear=False), \
                    mock.patch.object(
                        loader, "find_runtime", return_value=None):
                self.assertEqual(loader.find_loader(), os.path.abspath(path))

    def test_runtime_loader_path_is_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "WebView2Loader.dll")
            _touch(path)
            runtime = mock.Mock(loader_path=path)
            with mock.patch.dict(
                    os.environ, {loader.ENV_LOADER_PATH: ""}, clear=False), \
                    mock.patch.object(
                        loader, "find_runtime", return_value=runtime):
                self.assertEqual(loader.find_loader(), os.path.abspath(path))

    def test_path_fallback_is_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "WebView2Loader.dll")
            _touch(path)
            with mock.patch.dict(
                    os.environ,
                    {loader.ENV_LOADER_PATH: "", "PATH": tmp},
                    clear=False), \
                    mock.patch.object(
                        loader, "find_runtime", return_value=None):
                self.assertEqual(loader.find_loader(), os.path.abspath(path))

    def test_missing_loader_returns_none(self):
        with mock.patch.object(loader, "_candidate_paths", return_value=[]):
            self.assertIsNone(loader.find_loader())
            self.assertFalse(loader.loader_available())

    def test_load_loader_is_windows_only(self):
        with mock.patch.object(loader.sys, "platform", "linux"):
            with self.assertRaises(loader.WebView2LoaderError):
                loader.load_loader("C:/WebView2Loader.dll")


class LoaderBindingTest(unittest.TestCase):
    def test_required_functions_are_bound(self):
        names = {
            "CreateCoreWebView2EnvironmentWithOptions",
            "GetAvailableCoreWebView2BrowserVersionString",
            "CompareBrowserVersions",
        }
        dll = _FakeDLL(names)
        bound = loader.WebView2Loader("WebView2Loader.dll", dll)

        create = bound.create_environment_with_options
        self.assertEqual(
            create.argtypes,
            [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_void_p,
             ctypes.c_void_p])
        self.assertEqual(create.restype, loader.HRESULT)
        self.assertIsNone(bound.create_environment)

        version = bound.get_available_browser_version_string
        self.assertEqual(
            version.argtypes,
            [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_wchar_p)])
        compare = bound.compare_browser_versions
        self.assertEqual(
            compare.argtypes,
            [ctypes.c_wchar_p, ctypes.c_wchar_p,
             ctypes.POINTER(ctypes.c_int)])

    def test_missing_required_function_raises(self):
        with self.assertRaises(loader.WebView2LoaderError):
            loader.WebView2Loader("WebView2Loader.dll", _FakeDLL(set()))

    def test_succeeded(self):
        self.assertTrue(loader.succeeded(0))
        self.assertTrue(loader.succeeded(1))
        self.assertFalse(loader.succeeded(-1))


if __name__ == "__main__":
    unittest.main()
