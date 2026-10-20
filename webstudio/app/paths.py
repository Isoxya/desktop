# -*- coding: utf-8 -*-
"""Where WebStudio keeps its settings and user data.

The XDG Base Directory variables are read when these functions are called, so
tests and launchers can point the application at a temporary tree without
reloading modules.  The module-level paths in the rest of the application are
built from these helpers once, at import time.
"""

import os

from webstudio.platform import paths as platform_paths
from webstudio.platform.paths import IS_WINDOWS

APP_DIRNAME = "webstudio"


def _xdg_home(variable, fallback):
    """An absolute XDG base directory, using ``fallback`` when unset.

    Empty values are treated as unset.  The XDG specification also says that
    relative paths are invalid; those fall back too, instead of being resolved
    against the process's current directory.
    """
    value = os.environ.get(variable, "").strip()
    if value:
        expanded = os.path.abspath(os.path.expanduser(value))
        if os.path.isabs(value):
            return expanded
    return os.path.abspath(os.path.expanduser(fallback))


def config_home():
    """``$XDG_CONFIG_HOME`` (or ``~/.config``); ``%APPDATA%`` on Windows."""
    return platform_paths.config_home() if IS_WINDOWS else _xdg_home(
        "XDG_CONFIG_HOME", "~/.config")


def data_home():
    """``$XDG_DATA_HOME`` (or ``~/.local/share``)."""
    return platform_paths.data_home() if IS_WINDOWS else _xdg_home(
        "XDG_DATA_HOME", "~/.local/share")


def cache_home():
    """``$XDG_CACHE_HOME`` (or ``~/.cache``)."""
    return platform_paths.cache_home() if IS_WINDOWS else _xdg_home(
        "XDG_CACHE_HOME", "~/.cache")


def state_home():
    """``$XDG_STATE_HOME`` (or ``~/.local/state``)."""
    return platform_paths.state_home() if IS_WINDOWS else _xdg_home(
        "XDG_STATE_HOME", "~/.local/state")


def runtime_home():
    """``$XDG_RUNTIME_DIR``, falling back to the cache directory.

    Runtime files do not survive a reboot, so the cache is the safe fallback
    on systems that do not provide a runtime directory.  A relative runtime
    path is invalid under the XDG specification and is ignored.
    """
    if IS_WINDOWS:
        return platform_paths.runtime_dir()
    value = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if value and os.path.isabs(value):
        return os.path.abspath(os.path.expanduser(value))
    return cache_home()


def app_config_dir():
    """The application's settings directory."""
    return os.path.join(config_home(), APP_DIRNAME)


def app_data_dir():
    """The application's persistent data directory."""
    return os.path.join(data_home(), APP_DIRNAME)


def app_cache_dir():
    """The application's disposable cache directory."""
    return os.path.join(cache_home(), APP_DIRNAME)


def app_state_dir():
    """The application's logs, reports and recovery state."""
    return os.path.join(state_home(), APP_DIRNAME)


def app_runtime_dir():
    """The application's per-session runtime directory."""
    return os.path.join(runtime_home(), APP_DIRNAME)


# Short aliases for callers that already know they are asking about the app.
config_dir = app_config_dir
data_dir = app_data_dir
cache_dir = app_cache_dir
state_dir = app_state_dir
runtime_dir = app_runtime_dir


__all__ = [
    "APP_DIRNAME", "app_cache_dir", "app_config_dir", "app_data_dir",
    "app_runtime_dir", "app_state_dir", "cache_dir", "cache_home",
    "config_dir", "config_home", "data_dir", "data_home",
    "runtime_dir", "runtime_home", "state_dir", "state_home",
]
