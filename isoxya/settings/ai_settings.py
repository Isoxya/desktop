# -*- coding: utf-8 -*-
"""The application-wide AI provider settings."""

import copy

from isoxya.settings.storage import read_app_settings, write_app_settings


def load_ai_settings(default_config=None):
    """Read the application-wide AI settings, merged over the defaults."""
    from isoxya.ai.config import DEFAULT_AI_CONFIG, normalize_config

    base = copy.deepcopy(
        default_config if default_config is not None else DEFAULT_AI_CONFIG)
    stored = read_app_settings().get("ai_config")
    if not isinstance(stored, dict):
        return base

    merged = copy.deepcopy(base)
    merged.update(stored)
    # Response Format is no longer a global setting.
    merged.pop("format", None)
    # Keys live in the keyring, never in the settings file.
    merged["api_key"] = ""

    if default_config is None:
        merged = normalize_config(merged)
    return merged


def save_ai_settings(ai_config):
    """Persist the application-wide AI settings atomically.

    API keys are never written to the settings file.  A caller that still
    supplies one gets it moved to the keyring; the normal settings form stores
    keys itself so ordinary saves never touch the keyring.
    """
    clean = dict(ai_config or {})
    clean.pop("format", None)
    api_key = str(clean.pop("api_key", "") or "").strip()
    if api_key:
        from isoxya.ai.provider_keys import set_provider_api_key
        try:
            set_provider_api_key(
                str(clean.get("provider") or "").strip(), api_key)
        except Exception as exc:
            print(f"Could not save the AI API key in the keyring: {exc}")

    data = read_app_settings()
    data["ai_config"] = clean
    return write_app_settings(data)
