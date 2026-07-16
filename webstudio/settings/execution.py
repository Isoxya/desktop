# -*- coding: utf-8 -*-
"""Application-wide execution safety and recovery settings.

These settings describe how this installation runs workflows, so they belong
to *Preferences*, not to an individual project.  The module is deliberately
headless: the interpreter, the run window and project persistence all share
the same keys without importing GTK.
"""

EXECUTION_SETTING_KEYS = (
    "max_loop_iterations",
    "run_timeout",
    "run_journal",
    "failure_snapshots",
)

# Browser, profile and selector choices belong to the open project.  Older
# application settings stored them as defaults for future projects; they are
# ignored and removed so a new project always starts from the embedded
# browser and its Default profile.
BROWSER_SETTING_KEYS = (
    "browser",
    "browser_type",
    "browser_app_id",
    "browser_exec",
    "profile",
    "builtin_profile",
    "default_selector",
)

# Settings from older releases that no longer have a meaning.  They are
# removed when a project or the application settings are loaded or saved.
RETIRED_SETTING_KEYS = ("verbose_logging",)


def strip_retired_settings(config):
    """Return a config without settings that the app no longer supports."""
    if not isinstance(config, dict):
        return config
    cleaned = dict(config)
    for key in RETIRED_SETTING_KEYS:
        cleaned.pop(key, None)
    return cleaned


def strip_browser_settings(config):
    """Return an app config without project-only browser choices."""
    cleaned = strip_retired_settings(config)
    if not isinstance(cleaned, dict):
        return cleaned
    for key in BROWSER_SETTING_KEYS:
        cleaned.pop(key, None)
    return cleaned


def strip_app_settings(config):
    """Return only the settings that are stored application-wide."""
    return strip_browser_settings(config)


def execution_config(parent_window):
    """The live application-wide execution settings for a window.

    Real windows expose ``default_webdriver_config`` (now only the
    application-wide execution settings).  Headless callers and older fakes
    may only provide a project config; falling back to it keeps them usable
    without making a project's stored values authoritative inside the
    application.
    """
    config = getattr(parent_window, "default_webdriver_config", None)
    if not isinstance(config, dict):
        config = getattr(parent_window, "webdriver_config", None)
    return config if isinstance(config, dict) else {}


def strip_execution_settings(config):
    """Return a project config without app-wide or retired settings."""
    cleaned = strip_retired_settings(config)
    if not isinstance(cleaned, dict):
        return cleaned
    for key in EXECUTION_SETTING_KEYS:
        cleaned.pop(key, None)
    return cleaned
