# -*- coding: utf-8 -*-
"""The application-wide settings file.

It holds execution settings, AI provider configuration, and interface
preferences.  Browser and profile choices are project settings and are never
stored here.  A missing or corrupt file never raises: the app always starts
from usable defaults.
"""

import json
import os

from webstudio.settings.defaults import (
    APP_SETTINGS_PATH, DEFAULT_EXECUTION_CONFIG,
)
from webstudio.settings.execution import (
    BROWSER_SETTING_KEYS, EXECUTION_SETTING_KEYS, RETIRED_SETTING_KEYS,
    strip_app_settings,
)
from webstudio.utils.files import atomic_write_text


def read_app_settings():
    """The raw application settings file, or an empty dict.

    A missing or broken file never raises: the app always has usable
    defaults, and a corrupt file is reported instead of crashing the start.
    """
    try:
        with open(APP_SETTINGS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except Exception as exc:
        print(f"Could not read application settings, using defaults: {exc}")
        return {}
    return data if isinstance(data, dict) else {}


def write_app_settings(data):
    """Write the application settings file atomically.

    Returns ``True`` on success.  A write failure is reported but never fatal.
    """
    payload = json.dumps(data, indent=4)
    try:
        os.makedirs(os.path.dirname(APP_SETTINGS_PATH), exist_ok=True)
        atomic_write_text(APP_SETTINGS_PATH, payload)
        # Keep the settings file private; it holds provider configuration and
        # project paths even though API keys live in the keyring.
        try:
            os.chmod(APP_SETTINGS_PATH, 0o600)
        except OSError as exc:
            print(f"Could not restrict application settings permissions: {exc}")
        return True
    except Exception as exc:
        print(f"Could not save application settings: {exc}")
        return False


def load_app_settings(default_config=None):
    """Read the application-wide execution settings, merged over defaults.

    Unknown/failed reads fall back to ``DEFAULT_EXECUTION_CONFIG`` so the app
    always has usable settings; a corrupt file is never allowed to crash it.
    Browser keys in older files are deliberately ignored.
    """
    import copy

    base = strip_app_settings(copy.deepcopy(
        default_config if default_config is not None
        else DEFAULT_EXECUTION_CONFIG))
    data = read_app_settings()
    stored = data.get("webdriver_config")
    if stored is None:
        # Files written before the settings were grouped still hold the
        # webdriver config at the top level.  Recent files may be written
        # beside such an older file, so keep those actual execution keys.
        if "ai_config" in data or "ui_preferences" in data:
            stored = {}
        elif "recent_projects" in data:
            stored = {key: value for key, value in data.items()
                      if key != "recent_projects"}
        else:
            stored = data
    if not isinstance(stored, dict):
        return base
    merged = copy.deepcopy(base)
    merged.update(stored)
    return strip_app_settings(merged)


def save_app_settings(execution_config):
    """Persist the application-wide execution settings atomically.

    Returns ``True`` on success.  A write failure is reported but never fatal.
    Browser/profile choices are stripped here as a final guard, and the other
    sections of the settings file are kept as they are.
    """
    data = read_app_settings()
    # Old flat files may still have execution/browser keys at the top level.
    # They are now represented by ``webdriver_config`` and must not linger.
    obsolete = (BROWSER_SETTING_KEYS + EXECUTION_SETTING_KEYS
                + RETIRED_SETTING_KEYS)
    for key in obsolete:
        data.pop(key, None)
    data["webdriver_config"] = strip_app_settings(execution_config)
    return write_app_settings(data)
