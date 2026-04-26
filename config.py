# -*- coding: utf-8 -*-
import os

DEFAULT_VARIABLES = {
    "status": "active", 
    "count": 10, 
    "is_logged_in": True,
    "target_url": "https://duckduckgo.com",
    "tags": ["web", "automation", "test"],
    "user_profile": {"name": "Alice", "role": "admin"}
}

DEFAULT_WEBDRIVER_CONFIG = {
    "browser": "Chrome",
    "browser_type": "system",
    "browser_app_id": "com.google.Chrome",
    "browser_exec": "google-chrome",
    "profile": "Default",
    "default_selector": "XPath"
}

# The selectors a project may use by default.  The action catalog offers more
# locator strategies, but the project setting deliberately keeps this short.
DEFAULT_SELECTORS = (
    "XPath", "CSS Selector", "ID", "Class Name", "Name", "Tag Name",
)

DEFAULT_STATE_FILE_PATH = os.path.expanduser("~/.config/webstudio/projects/default_project.webstudio")

# Application-wide settings live next to the projects.  They are the template a
# brand-new project starts from: editing *Project Settings* only touches the
# open project, while *Configuration & Settings* edits these app-wide defaults.
APP_SETTINGS_PATH = os.path.expanduser("~/.config/webstudio/app_settings.json")


def _read_app_settings():
    """The raw application settings file, or an empty dict.

    A missing or broken file never raises: the app always has usable
    defaults, and a corrupt file is reported instead of crashing the start.
    """
    import json

    try:
        with open(APP_SETTINGS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except Exception as exc:
        print(f"Could not read application settings, using defaults: {exc}")
        return {}
    return data if isinstance(data, dict) else {}


def _write_app_settings(data):
    """Write the application settings file atomically.

    Returns ``True`` on success.  A write failure is reported but never fatal.
    """
    import json

    from webstudio.utils.helpers import atomic_write_text

    payload = json.dumps(data, indent=4)
    try:
        os.makedirs(os.path.dirname(APP_SETTINGS_PATH), exist_ok=True)
        atomic_write_text(APP_SETTINGS_PATH, payload)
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

    base = copy.deepcopy(default_config if default_config is not None
                         else DEFAULT_WEBDRIVER_CONFIG)
    data = _read_app_settings()
    stored = data.get("webdriver_config")
    if stored is None:
        # Files written before the settings were grouped still hold the
        # webdriver config at the top level -- unless the file only holds
        # another section, which must not leak into this config.
        stored = {} if "ai_config" in data else data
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
    data = _read_app_settings()
    data["webdriver_config"] = webdriver_config
    return _write_app_settings(data)


def load_ai_settings(default_config=None):
    """Read the application-wide AI settings, merged over the defaults."""
    import copy

    from webstudio.ai import DEFAULT_AI_CONFIG

    base = copy.deepcopy(default_config if default_config is not None
                         else DEFAULT_AI_CONFIG)
    stored = _read_app_settings().get("ai_config")
    if not isinstance(stored, dict):
        return base
    merged = copy.deepcopy(base)
    merged.update(stored)
    return merged


def save_ai_settings(ai_config):
    """Persist the application-wide AI settings atomically."""
    data = _read_app_settings()
    data["ai_config"] = ai_config
    return _write_app_settings(data)
