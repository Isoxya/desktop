# -*- coding: utf-8 -*-
"""The application-wide AI provider settings."""

import copy

from webstudio.settings.storage import read_app_settings, write_app_settings


def load_ai_settings(default_config=None):
    """Read the application-wide AI settings, merged over the defaults."""
    from webstudio.ai.config import DEFAULT_AI_CONFIG, normalize_config

    base = copy.deepcopy(
        default_config if default_config is not None else DEFAULT_AI_CONFIG)
    stored = read_app_settings().get("ai_config")
    if not isinstance(stored, dict):
        return base
    merged = copy.deepcopy(base)
    merged.update(stored)
    # Response Format used to be a global setting.  It is gone now, so a
    # value left in an older settings file must not quietly force JSON on
    # every request.
    merged.pop("format", None)
    if default_config is None:
        # Lift the old defaults in the settings dialog too, so what the user
        # sees matches the context and timeout the agent actually uses.
        merged = normalize_config(merged)
    return merged


def save_ai_settings(ai_config):
    """Persist the application-wide AI settings atomically."""
    clean = dict(ai_config or {})
    clean.pop("format", None)
    data = read_app_settings()
    data["ai_config"] = clean
    return write_app_settings(data)
