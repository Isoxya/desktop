# -*- coding: utf-8 -*-
"""The application-wide settings file.

It holds execution settings, AI provider configuration, and interface
preferences.  Browser and profile choices are project settings and are never
stored here.  A missing or corrupt file never raises: the app always starts
from usable defaults.
"""

import json
import os

from isoxya.app.logging import get_logger
from isoxya.settings.defaults import (
    APP_SETTINGS_PATH, DEFAULT_EXECUTION_CONFIG,
)
from isoxya.settings.execution import strip_app_settings
from isoxya.utils.files import atomic_write_text

LOG = get_logger("settings.storage")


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
        LOG.warning(
            "Could not read application settings, using defaults: %s", exc)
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
            LOG.warning(
                "Could not restrict application settings permissions: %s",
                exc)
        return True
    except Exception as exc:
        LOG.warning("Could not save application settings: %s", exc)
        return False


def load_app_settings(default_config=None):
    """Read the application-wide execution settings, merged over defaults.

    Unknown/failed reads fall back to ``DEFAULT_EXECUTION_CONFIG`` so the app
    always has usable settings; a corrupt file is never allowed to crash it.
    """
    import copy

    base = strip_app_settings(copy.deepcopy(
        default_config if default_config is not None
        else DEFAULT_EXECUTION_CONFIG))
    stored = read_app_settings().get("webdriver_config")
    if not isinstance(stored, dict):
        return base
    merged = copy.deepcopy(base)
    merged.update(stored)
    return strip_app_settings(merged)


def save_app_settings(execution_config):
    """Persist the application-wide execution settings atomically.

    Returns ``True`` on success.  A write failure is reported but never fatal.
    Only application-wide execution settings are stored here; the other
    sections of the settings file are kept as they are.
    """
    data = read_app_settings()
    data["webdriver_config"] = strip_app_settings(execution_config)
    return write_app_settings(data)
