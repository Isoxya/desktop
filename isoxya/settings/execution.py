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

def strip_app_settings(config):
    """Return only the settings that are stored application-wide."""
    if not isinstance(config, dict):
        return config
    return {key: value for key, value in config.items()
            if key in EXECUTION_SETTING_KEYS}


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
    """Return a project config without application-wide settings."""
    if not isinstance(config, dict):
        return config
    return {key: value for key, value in config.items()
            if key not in EXECUTION_SETTING_KEYS}
