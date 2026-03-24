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

DEFAULT_STATE_FILE_PATH = os.path.expanduser("~/.config/webstudio/projects/default_project.webstudio")

# Application-wide settings live next to the projects.  They are the template a
# brand-new project starts from: editing *Project Settings* only touches the
# open project, while *Configuration & Settings* edits these app-wide defaults.
APP_SETTINGS_PATH = os.path.expanduser("~/.config/webstudio/app_settings.json")


def load_app_settings(default_config=None):
    """Read the application-wide webdriver config, merged over the defaults.

    Unknown/failed reads fall back to ``DEFAULT_WEBDRIVER_CONFIG`` so the app
    always has a usable template; a corrupt file is never allowed to crash it.
    """
    import copy
    import json

    base = copy.deepcopy(default_config if default_config is not None
                         else DEFAULT_WEBDRIVER_CONFIG)
    try:
        with open(APP_SETTINGS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return base
    except Exception as exc:
        print(f"Could not read application settings, using defaults: {exc}")
        return base
    if not isinstance(data, dict):
        return base
    stored = data.get("webdriver_config", data)
    if not isinstance(stored, dict):
        return base
    merged = copy.deepcopy(base)
    merged.update(stored)
    return merged


def save_app_settings(webdriver_config):
    """Persist the application-wide webdriver config atomically.

    Returns ``True`` on success.  A write failure is reported but never fatal.
    """
    import json
    import os as _os
    import tempfile

    from webstudio.utils.helpers import atomic_write_text

    payload = json.dumps({"webdriver_config": webdriver_config}, indent=4)
    try:
        _os.makedirs(_os.path.dirname(APP_SETTINGS_PATH), exist_ok=True)
        atomic_write_text(APP_SETTINGS_PATH, payload)
        return True
    except Exception as exc:
        print(f"Could not save application settings: {exc}")
        return False
