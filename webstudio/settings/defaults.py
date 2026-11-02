# -*- coding: utf-8 -*-
"""The defaults a new project and a new installation start from."""

import os

from webstudio.app.paths import app_config_dir
from webstudio.settings.failure import FAILURE_ASK

DEFAULT_VARIABLES = {
    "status": "active",
    "count": 10,
    "is_logged_in": True,
    "target_url": "https://duckduckgo.com",
    "tags": ["web", "automation", "test"],
    "user_profile": {"name": "Alice", "role": "admin"},
}

# Browser and profile choices are project settings.  A new project always
# starts with the embedded browser and its Default profile, regardless of the
# browser/profile selected by any other project.
DEFAULT_PROJECT_CONFIG = {
    "browser": "Builtin",
    "browser_type": "builtin",
    "builtin_profile": "Default",
    "default_selector": "XPath",
    # What a failed action does.  ``ask`` is the historical behavior: keep
    # the run paused with Retry/Skip.  See ``webstudio.settings.failure``.
    "on_run_end_fail": FAILURE_ASK,
    # Seconds a run started from the project manager waits for Retry or Skip
    # before it ends as failed.  0 waits until the user decides.
    "failure_wait": 0,
}

# Application-wide execution safety and recovery settings.  They live in the
# app settings file; projects never store their own copy.
DEFAULT_EXECUTION_CONFIG = {
    # Safety limits for long-running workflows.  0 means unlimited for both.
    "max_loop_iterations": 10000,
    "run_timeout": 0,
    # Durable recovery is opt-in: a journal is written after each action only
    # when Preferences > Execution enables it.
    "run_journal": False,
    # Failure artifacts are opt-in because a DOM snapshot can contain
    # sensitive page data.  Only the report directory ever receives them.
    "failure_snapshots": False,
}

# Backwards-compatible combined defaults.  Project persistence strips the
# execution keys, and application settings strip the browser keys, so the two
# scopes never bleed into one another.
DEFAULT_WEBDRIVER_CONFIG = {
    **DEFAULT_PROJECT_CONFIG,
    **DEFAULT_EXECUTION_CONFIG,
}

# Application-wide presentation choices.  These are deliberately separate from
# the WebDriver template: a new project should not inherit a UI preference as
# if it were a browser setting.
DEFAULT_UI_PREFERENCES = {
    "show_variable_thumbnails": True,
    # Debug options add breakpoint toggles, the paused-run step toolbar, and
    # the run-report button.  They are application-wide because they are
    # presentation choices, not part of a project's automation.  A fresh
    # install starts with the cleaner non-debug interface; users can turn
    # them on in Preferences.
    "debug_options": False,
    # Closing the last window leaves WebStudio running without one, so it can
    # be brought back at once.  Off by default: closing the window quits.
    "run_in_background": False,
    # Linux can run the embedded browser on WebKitGTK or on the CEF
    # off-screen runtime.  WebKitGTK is the default because it follows the
    # desktop theme and ships with the distribution.  Compatibility mode is
    # intentionally off by default; Windows always uses CEF.
    "compatibility_mode": False,
}

# Browser recording starts with the two action types that are most often
# produced by ordinary navigation rather than an intentional step.  An
# explicitly saved empty list still means "record every supported action".
DEFAULT_RECORDER_IGNORE_ACTIONS = (
    "Hover_Over_Element",
    "Scroll_by_Pixels",
)

# The selectors a project may use by default.  The action catalog offers more
# locator strategies, but the project setting deliberately keeps this short.
DEFAULT_SELECTORS = (
    "XPath", "CSS Selector", "ID", "Class Name", "Name", "Tag Name",
)

# Application-wide settings live in the XDG config directory, while projects
# live in the data directory.  They hold execution and interface preferences,
# not browser choices: editing *Configure* only touches the open project,
# while *Preferences* edits shared behavior.
APP_SETTINGS_PATH = os.path.join(app_config_dir(), "app_settings.json")
