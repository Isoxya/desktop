# -*- coding: utf-8 -*-
"""Locate and load the official ``WebView2Loader.dll``.

The loader is a small, Microsoft-shipped DLL.  It exposes the entry points
that create a WebView2 environment and query the installed browser version;
the COM interfaces themselves are bound separately.  Keeping discovery and
loading in one GTK-free module lets the backend report a precise missing-loader
state without importing GTK.
"""

import ctypes
import os
import sys

from webstudio.browser.chromium.runtime import ENV_LOADER_PATH, find_runtime


HRESULT = ctypes.c_int32
PCWSTR = ctypes.c_wchar_p


class WebView2LoaderError(RuntimeError):
    """``WebView2Loader.dll`` is missing or cannot be bound."""


class WebView2Loader:
    """A loaded ``WebView2Loader.dll`` with typed entry points."""

    def __init__(self, path, dll):
        self.path = path
        self.dll = dll
        self.create_environment_with_options = self._bind(
            "CreateCoreWebView2EnvironmentWithOptions",
            [PCWSTR, PCWSTR, ctypes.c_void_p, ctypes.c_void_p],
            HRESULT,
        )
        self.create_environment = self._optional(
            "CreateCoreWebView2Environment",
            [ctypes.c_void_p, ctypes.c_void_p],
            HRESULT,
        )
        self.get_available_browser_version_string = self._bind(
            "GetAvailableCoreWebView2BrowserVersionString",
            [PCWSTR, ctypes.POINTER(PCWSTR)],
            HRESULT,
        )
        self.compare_browser_versions = self._bind(
            "CompareBrowserVersions",
            [PCWSTR, PCWSTR, ctypes.POINTER(ctypes.c_int)],
            HRESULT,
        )

    def _bind(self, name, argtypes, restype):
        try:
            function = getattr(self.dll, name)
        except AttributeError as exc:
            raise WebView2LoaderError(
                f"WebView2Loader.dll does not export {name}.") from exc
        function.argtypes = argtypes
        function.restype = restype
        return function

    def _optional(self, name, argtypes, restype):
        try:
            function = getattr(self.dll, name)
        except AttributeError:
            return None
        function.argtypes = argtypes
        function.restype = restype
        return function

    def browser_version(self):
        """The installed Evergreen Runtime version, or an empty string."""
        version = PCWSTR()
        result = self.get_available_browser_version_string(
            None, ctypes.byref(version))
        if result < 0:
            return ""
        value = version.value or ""
        _co_task_mem_free(version)
        return value

    def compare_versions(self, first, second):
        """Compare two WebView2 version strings."""
        result = ctypes.c_int(0)
        code = self.compare_browser_versions(
            str(first or ""), str(second or ""), ctypes.byref(result))
        if code < 0:
            raise WebView2LoaderError(
                f"CompareBrowserVersions failed with HRESULT 0x{code & 0xffffffff:08x}.")
        return result.value


def succeeded(result):
    """Whether an HRESULT is a success code."""
    return int(result) >= 0


def _co_task_mem_free(value):
    try:
        ole32 = ctypes.windll.ole32
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        ole32.CoTaskMemFree.restype = None
        ole32.CoTaskMemFree(ctypes.cast(value, ctypes.c_void_p))
    except Exception:
        pass


def _candidate_paths():
    override = str(os.environ.get(ENV_LOADER_PATH) or "").strip()
    if override:
        yield os.path.abspath(os.path.expanduser(override))

    runtime = find_runtime()
    if runtime is not None and runtime.loader_path:
        yield os.path.abspath(os.path.expanduser(runtime.loader_path))

    folders = [
        os.path.dirname(os.path.abspath(sys.executable)),
        os.path.dirname(os.path.abspath(__file__)),
    ]
    for folder in folders:
        yield os.path.join(folder, "WebView2Loader.dll")

    for folder in str(os.environ.get("PATH") or "").split(os.pathsep):
        if folder:
            yield os.path.join(folder, "WebView2Loader.dll")


def find_loader():
    """The first usable ``WebView2Loader.dll`` path, or ``None``."""
    seen = set()
    for candidate in _candidate_paths():
        if not candidate:
            continue
        normalized = os.path.normcase(os.path.abspath(candidate))
        if normalized in seen:
            continue
        seen.add(normalized)
        if os.path.isfile(candidate):
            return os.path.abspath(candidate)
    return None


def loader_available():
    """Whether a loader DLL can be found and loaded on this platform."""
    return sys.platform == "win32" and find_loader() is not None


def load_loader(path=None):
    """Load and bind a ``WebView2Loader.dll``."""
    if sys.platform != "win32":
        raise WebView2LoaderError(
            "WebView2Loader.dll can only be loaded on Windows.")
    path = path or find_loader()
    if not path:
        raise WebView2LoaderError(
            "WebView2Loader.dll was not found. Ship it beside WebStudio or "
            f"set {ENV_LOADER_PATH}.")
    try:
        dll = ctypes.WinDLL(path)
    except OSError as exc:
        raise WebView2LoaderError(
            f"Could not load {path}: {exc}") from exc
    return WebView2Loader(os.path.abspath(path), dll)


__all__ = [
    "ENV_LOADER_PATH", "WebView2Loader", "WebView2LoaderError",
    "find_loader", "load_loader", "loader_available", "succeeded",
]
