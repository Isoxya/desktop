# -*- coding: utf-8 -*-
"""The application-wide settings file.

It holds the WebDriver template, AI provider configuration, and interface
preferences.  A missing or corrupt file never raises: the app always starts
from usable defaults.
"""

import json
import os

from webstudio.settings.defaults import APP_SETTINGS_PATH, DEFAULT_WEBDRIVER_CONFIG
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
        # The settings file can contain an API key.  Keep it private even when
        # an older version created it with a broader mode.
        try:
            os.chmod(APP_SETTINGS_PATH, 0o600)
        except OSError as exc:
            print(f"Could not restrict application settings permissions: {exc}")
        return True
    except Exception as exc:
        print(f"Could not save application settings: {exc}")
        return False


def load_app_settings(default_config=None):
    """Read the application-wide webdriver config, merged over the defaults.

    Unknown/failed reads fall back to ``DEFAULT_WEBDRIVER_CONFIG`` so the app
    always has a usable template; a corrupt file is never allowed to crash it.
    """
    import copy

    base = copy.deepcopy(
        default_config if default_config is not None
        else DEFAULT_WEBDRIVER_CONFIG)
    data = read_app_settings()
    stored = data.get("webdriver_config")
    if stored is None:
        # Files written before the settings were grouped still hold the
        # webdriver config at the top level.  Recent files may be written
        # beside such an older file, so keep those actual WebDriver keys.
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
    return merged


def save_app_settings(webdriver_config):
    """Persist the application-wide webdriver config atomically.

    Returns ``True`` on success.  A write failure is reported but never fatal.
    The other sections of the settings file are kept as they are.
    """
    data = read_app_settings()
    data["webdriver_config"] = webdriver_config
    return write_app_settings(data)
