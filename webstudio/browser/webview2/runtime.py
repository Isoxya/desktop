# -*- coding: utf-8 -*-
"""Locate the Microsoft Edge WebView2 Evergreen Runtime.

The runtime is installed by Microsoft and is separate from WebStudio's own
``WebView2Loader.dll`` binding.  This module only answers "is a runtime
installed, where is it, and which version is it?"; it does not load COM or
create a controller.
"""

import os
import sys
from dataclasses import dataclass


IS_WINDOWS = sys.platform == "win32"

ENV_BROWSER_FOLDER = "WEBVIEW2_BROWSER_EXECUTABLE_FOLDER"
ENV_LOADER_PATH = "WEBVIEW2_LOADER_PATH"

_CLIENT_KEY = r"Software\Microsoft\EdgeUpdate\Clients"
_CLIENT_KEY_WOW = r"Software\WOW6432Node\Microsoft\EdgeUpdate\Clients"


@dataclass(frozen=True)
class WebView2Runtime:
    """One installed Evergreen Runtime."""

    version: str
    client_path: str
    loader_path: str = ""

    @property
    def executable(self):
        return os.path.join(self.client_path, "msedgewebview2.exe")

    @property
    def available(self):
        return bool(self.version and self.client_path)


def _version_key(value):
    parts = []
    for part in str(value or "").replace(",", ".").split("."):
        try:
            parts.append(int(part))
        except (TypeError, ValueError):
            parts.append(0)
    return tuple(parts)


def _loader_path():
    override = str(os.environ.get(ENV_LOADER_PATH) or "").strip()
    if override and os.path.isfile(override):
        return os.path.abspath(os.path.expanduser(override))
    folders = [os.path.dirname(os.path.abspath(sys.executable))]
    folders.append(os.path.dirname(os.path.abspath(__file__)))
    for folder in folders:
        candidate = os.path.join(folder, "WebView2Loader.dll")
        if os.path.isfile(candidate):
            return candidate
    return ""


def _runtime_from_folder(folder, version=""):
    """Build a runtime record from a client folder or its parent."""
    folder = os.path.abspath(os.path.expanduser(str(folder or "")))
    if not folder:
        return None
    if os.path.isfile(os.path.join(folder, "msedgewebview2.exe")):
        return WebView2Runtime(
            version or os.path.basename(folder), folder, _loader_path())
    try:
        children = [entry.path for entry in os.scandir(folder)
                    if entry.is_dir()]
    except OSError:
        return None
    runtimes = []
    for child in children:
        if os.path.isfile(os.path.join(child, "msedgewebview2.exe")):
            runtimes.append(WebView2Runtime(
                os.path.basename(child), child, _loader_path()))
    if not runtimes:
        return None
    return max(runtimes, key=lambda item: _version_key(item.version))


def _from_env():
    folder = str(os.environ.get(ENV_BROWSER_FOLDER) or "").strip()
    return _runtime_from_folder(folder) if folder else None


def _client_folder(version):
    for variable in ("ProgramFiles(x86)", "ProgramFiles"):
        base = str(os.environ.get(variable) or "").strip()
        if not base:
            continue
        folder = os.path.join(
            base, "Microsoft", "EdgeWebView", "Application", str(version))
        if os.path.isdir(folder):
            return folder
    return ""


def _query(key, name):
    try:
        import winreg
        return str(winreg.QueryValueEx(key, name)[0])
    except (ImportError, OSError):
        return ""


def _from_registry():
    if not IS_WINDOWS:
        return None
    try:
        import winreg
    except ImportError:  # pragma: no cover - only on non-Windows
        return None

    found = []
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for path in (_CLIENT_KEY, _CLIENT_KEY_WOW):
            try:
                with winreg.OpenKey(hive, path) as clients:
                    count = winreg.QueryInfoKey(clients)[0]
                    for index in range(count):
                        try:
                            child_name = winreg.EnumKey(clients, index)
                            with winreg.OpenKey(clients, child_name) as client:
                                display = _query(client, "name")
                                if "webview2" not in display.lower():
                                    continue
                                version = _query(client, "pv")
                                location = _query(client, "InstallLocation")
                                runtime = (
                                    _runtime_from_folder(location, version)
                                    if location else None)
                                if runtime is None:
                                    folder = _client_folder(version)
                                    runtime = (
                                        _runtime_from_folder(folder, version)
                                        if folder else None)
                                if runtime is not None:
                                    found.append(runtime)
                        except OSError:
                            continue
            except OSError:
                continue
    if not found:
        return None
    return max(found, key=lambda item: _version_key(item.version))


def _application_roots():
    for variable in ("ProgramFiles(x86)", "ProgramFiles"):
        base = str(os.environ.get(variable) or "").strip()
        if base:
            yield os.path.join(
                base, "Microsoft", "EdgeWebView", "Application")


def _from_filesystem():
    found = []
    for root in _application_roots():
        try:
            children = [entry.path for entry in os.scandir(root)
                        if entry.is_dir()]
        except OSError:
            continue
        for child in children:
            if os.path.isfile(os.path.join(child, "msedgewebview2.exe")):
                found.append(WebView2Runtime(
                    os.path.basename(child), child, _loader_path()))
    if not found:
        return None
    return max(found, key=lambda item: _version_key(item.version))


def find_runtime():
    """The newest installed Evergreen Runtime, or ``None``."""
    if not IS_WINDOWS:
        return None
    for finder in (_from_env, _from_registry, _from_filesystem):
        runtime = finder()
        if runtime is not None:
            return runtime
    return None


def runtime_available():
    """Whether an Evergreen Runtime is installed."""
    return find_runtime() is not None


def runtime_search_paths():
    """The folders checked by the filesystem fallback, for diagnostics."""
    return list(_application_roots())


__all__ = [
    "ENV_BROWSER_FOLDER", "ENV_LOADER_PATH", "WebView2Runtime", "find_runtime",
    "runtime_available", "runtime_search_paths",
]
