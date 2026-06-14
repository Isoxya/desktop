# -*- coding: utf-8 -*-
"""Application-wide browser recorder preferences.

Recorder filters describe how this installation records, not what a project
does.  They therefore live beside the other application settings and are saved
directly, without going through the project command engine.
"""

import json

from webstudio.settings.defaults import DEFAULT_RECORDER_IGNORE_ACTIONS
from webstudio.settings.storage import read_app_settings, write_app_settings


RECORDER_PREFERENCES_KEY = "recorder_preferences"


def _normalize_ignore_actions(value):
    """Return a stable, de-duplicated list of action names."""
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            value = json.loads(text)
        except (TypeError, ValueError):
            value = [item.strip() for item in text.split(",")]
    if not isinstance(value, (list, tuple, set)):
        return []
    names = {
        str(item).strip()
        for item in value
        if str(item).strip()
    }
    return sorted(names)


def load_recorder_ignore_actions():
    """Read the action types the browser recorder should not write.

    A missing section or missing key means the user has never changed the
    filters, so the installation defaults apply.  An explicitly saved empty
    list is different: it means the user chose to record everything.
    """
    stored = read_app_settings().get(RECORDER_PREFERENCES_KEY)
    if not isinstance(stored, dict):
        return list(DEFAULT_RECORDER_IGNORE_ACTIONS)
    if "ignore_actions" not in stored:
        return list(DEFAULT_RECORDER_IGNORE_ACTIONS)
    return _normalize_ignore_actions(stored.get("ignore_actions"))


def save_recorder_ignore_actions(action_names):
    """Persist the recorder filters, keeping unrelated preferences intact."""
    data = read_app_settings()
    stored = data.get(RECORDER_PREFERENCES_KEY)
    section = dict(stored) if isinstance(stored, dict) else {}
    section["ignore_actions"] = _normalize_ignore_actions(action_names)
    data[RECORDER_PREFERENCES_KEY] = section
    return write_app_settings(data)


__all__ = [
    "RECORDER_PREFERENCES_KEY", "load_recorder_ignore_actions",
    "save_recorder_ignore_actions",
]
