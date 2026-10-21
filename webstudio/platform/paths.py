# -*- coding: utf-8 -*-
"""Application paths for Windows, mirroring the XDG helpers."""

import os
import re
import sys

IS_WINDOWS = sys.platform == "win32"
APP_DIRNAME = "webstudio"

# The command palette separates arguments with ``\``, so a Windows path in a
# command is written with forward slashes: ``c/users/alice/Desktop``.  Match
# that drive-letter spelling separately from an already absolute ``C:/...``
# path.  A bare relative path such as ``Documents/report.csv`` is left alone.
_DRIVE_RELATIVE = re.compile(r"^([A-Za-z])/(.*)$")
_DRIVE_FORWARD = re.compile(r"^([A-Za-z]):/(.*)$")


def normalize_user_path(value):
    """Normalize a path written in the command palette's forward-slash style.

    Windows paths in the palette use ``c/users/alice/Desktop`` instead of
    ``c:\\users\\alice\\Desktop`` so the backslash separator does not need
    escaping.  This turns that spelling into a native absolute path.  Other
    platforms and untouched spellings are returned unchanged.
    """
    text = str(value or "")
    if not IS_WINDOWS:
        return text
    match = _DRIVE_RELATIVE.match(text) or _DRIVE_FORWARD.match(text)
    if match is None:
        return text
    return f"{match.group(1).upper()}:\\" + match.group(2).replace("/", "\\")


def _env(name):
    value = str(os.environ.get(name) or "").strip()
    return value or None


def _windows_folder(env_name, suffix):
    override = _env("WEBSTUDIO_" + env_name)
    if override:
        return os.path.abspath(os.path.expanduser(override))
    base = _env("LOCALAPPDATA") or _env("APPDATA") \
        or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return os.path.join(base, APP_DIRNAME.capitalize(), suffix)


def config_home():
    if IS_WINDOWS:
        base = _env("APPDATA") \
            or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
        override = _env("WEBSTUDIO_CONFIG_HOME")
        return os.path.abspath(os.path.expanduser(
            override)) if override else os.path.join(base, "WebStudio")
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config")


def data_home():
    if IS_WINDOWS:
        return _windows_folder("DATA_HOME", "Data")
    return os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share")


def cache_home():
    if IS_WINDOWS:
        return _windows_folder("CACHE_HOME", "Cache")
    return os.environ.get("XDG_CACHE_HOME") or os.path.join(
        os.path.expanduser("~"), ".cache")


def state_home():
    if IS_WINDOWS:
        return _windows_folder("STATE_HOME", "State")
    return os.environ.get("XDG_STATE_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "state")


def runtime_dir():
    if IS_WINDOWS:
        return _windows_folder("RUNTIME_DIR", "Runtime")
    return os.environ.get("XDG_RUNTIME_DIR") or os.path.join(
        cache_home(), "runtime")


def downloads_dir():
    override = _env("WEBSTUDIO_DOWNLOADS_DIR")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    if IS_WINDOWS:
        return os.path.join(os.path.expanduser("~"), "Downloads")
    configured = _env("XDG_DOWNLOAD_DIR")
    return configured or os.path.join(os.path.expanduser("~"), "Downloads")
