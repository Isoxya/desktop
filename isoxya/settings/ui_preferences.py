# -*- coding: utf-8 -*-
"""Application-wide interface preferences.

These settings affect how the application presents data; they do not belong to
a project and are not part of the WebDriver template.  They live in their own
section of ``app_settings.json`` so future UI preferences can be added without
overloading the browser configuration.
"""

import copy

from isoxya.settings.defaults import DEFAULT_SELECTORS, DEFAULT_UI_PREFERENCES
from isoxya.settings.storage import read_app_settings, write_app_settings
from isoxya.settings.triggers import (
    DEFAULT_WEBHOOK_PORT, MAX_WEBHOOK_PORT, MIN_WEBHOOK_PORT,
)

RECORDER_MODE_NORMAL = "normal"
RECORDER_MODE_COORDINATES = "coordinates"
RECORDER_MODES = (RECORDER_MODE_NORMAL, RECORDER_MODE_COORDINATES)


def _canonical_selector(value):
    """A selector spelling from the shared list, or ``None``."""
    text = str(value or "").strip()
    for option in DEFAULT_SELECTORS:
        if text.lower() == option.lower():
            return option
    return None


def _stored_selector(value):
    """Normalize the eyedropper preference, keeping empty as a sentinel."""
    if not str(value or "").strip():
        return ""
    return _canonical_selector(value) or ""


def _stored_recorder_mode(value):
    """Normalize the recorder mode, falling back to ordinary recording."""
    text = str(value or "").strip().lower()
    return text if text in RECORDER_MODES else RECORDER_MODE_NORMAL


def _stored_webhook_port(value):
    """Normalize the local webhook listener port."""
    try:
        port = int(value)
    except (TypeError, ValueError):
        return DEFAULT_WEBHOOK_PORT
    if not MIN_WEBHOOK_PORT <= port <= MAX_WEBHOOK_PORT:
        return DEFAULT_WEBHOOK_PORT
    return port


def load_ui_preferences(default_config=None):
    """Read the interface preferences, merged over the defaults.

    Unknown keys are preserved so a newer build's preferences are not lost when
    an older build saves the file.  A missing or corrupt section falls back to
    the defaults instead of failing application startup.
    """
    base = copy.deepcopy(
        default_config if default_config is not None
        else DEFAULT_UI_PREFERENCES)
    stored = read_app_settings().get("ui_preferences")
    if not isinstance(stored, dict):
        return base

    merged = copy.deepcopy(base)
    merged.update(stored)
    if not isinstance(merged.get("show_variable_thumbnails"), bool):
        merged["show_variable_thumbnails"] = base.get(
            "show_variable_thumbnails",
            DEFAULT_UI_PREFERENCES["show_variable_thumbnails"])
    if not isinstance(merged.get("debug_options"), bool):
        merged["debug_options"] = base.get(
            "debug_options", DEFAULT_UI_PREFERENCES["debug_options"])
    if not isinstance(merged.get("run_in_background"), bool):
        merged["run_in_background"] = base.get(
            "run_in_background", DEFAULT_UI_PREFERENCES["run_in_background"])
    merged["webhook_port"] = _stored_webhook_port(
        merged.get("webhook_port"))
    merged["eyedropper_selector"] = _stored_selector(
        merged.get("eyedropper_selector"))
    if "recorder_mode" in merged:
        merged["recorder_mode"] = _stored_recorder_mode(
            merged.get("recorder_mode"))
    return merged


def save_ui_preferences(ui_preferences):
    """Persist the interface preferences atomically.

    Other sections of the application settings file are kept as they are.
    Returns ``True`` on success; a write failure is reported but never fatal.
    """
    clean = copy.deepcopy(ui_preferences) if isinstance(ui_preferences, dict) else {}
    value = clean.get(
        "show_variable_thumbnails",
        DEFAULT_UI_PREFERENCES["show_variable_thumbnails"])
    clean["show_variable_thumbnails"] = (
        value if isinstance(value, bool)
        else DEFAULT_UI_PREFERENCES["show_variable_thumbnails"])
    debug_options = clean.get(
        "debug_options", DEFAULT_UI_PREFERENCES["debug_options"])
    clean["debug_options"] = (
        debug_options if isinstance(debug_options, bool)
        else DEFAULT_UI_PREFERENCES["debug_options"])
    background = clean.get(
        "run_in_background", DEFAULT_UI_PREFERENCES["run_in_background"])
    clean["run_in_background"] = (
        background if isinstance(background, bool)
        else DEFAULT_UI_PREFERENCES["run_in_background"])
    clean["webhook_port"] = _stored_webhook_port(clean.get("webhook_port"))
    clean["eyedropper_selector"] = _stored_selector(
        clean.get("eyedropper_selector"))
    if "recorder_mode" in clean:
        clean["recorder_mode"] = _stored_recorder_mode(
            clean.get("recorder_mode"))
    data = read_app_settings()
    data["ui_preferences"] = clean
    return write_app_settings(data)


def eyedropper_selector(preferences=None, fallback=None):
    """The selector type the eyedropper should generate.

    An explicit menu choice wins.  Otherwise the open project's Default
    Selector is used, preserving the old behavior until the user overrides it
    from the eyedropper itself.
    """
    stored = ""
    if isinstance(preferences, dict):
        stored = _stored_selector(preferences.get("eyedropper_selector"))
    return (stored or _canonical_selector(fallback)
            or DEFAULT_SELECTORS[0])


def recorder_mode(preferences=None):
    """Which kind of recording the status-bar record button performs."""
    if not isinstance(preferences, dict):
        return RECORDER_MODE_NORMAL
    return _stored_recorder_mode(preferences.get("recorder_mode"))


def variable_thumbnails_enabled(preferences=None):
    """Whether file/folder previews should be shown in the variables list."""
    if not isinstance(preferences, dict):
        return bool(DEFAULT_UI_PREFERENCES["show_variable_thumbnails"])
    return bool(preferences.get(
        "show_variable_thumbnails",
        DEFAULT_UI_PREFERENCES["show_variable_thumbnails"],
    ))


def debug_options_enabled(preferences=None):
    """Whether breakpoints, stepping, and run reports are available."""
    if not isinstance(preferences, dict):
        return bool(DEFAULT_UI_PREFERENCES["debug_options"])
    return bool(preferences.get(
        "debug_options",
        DEFAULT_UI_PREFERENCES["debug_options"],
    ))


def background_mode_enabled(preferences=None):
    """Whether closing the last window leaves the application running."""
    if not isinstance(preferences, dict):
        return bool(DEFAULT_UI_PREFERENCES["run_in_background"])
    return bool(preferences.get(
        "run_in_background", DEFAULT_UI_PREFERENCES["run_in_background"]))


def webhook_port(preferences=None):
    """The loopback port for inbound webhook triggers."""
    if not isinstance(preferences, dict):
        return DEFAULT_WEBHOOK_PORT
    return _stored_webhook_port(preferences.get("webhook_port"))
