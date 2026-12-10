# -*- coding: utf-8 -*-
"""The defaults a new project and a new installation start from."""

import os

from isoxya.app.paths import app_config_dir
from isoxya.settings.failure import (
    DEFAULT_FAILURE_MAX_RETRIES, DEFAULT_FAILURE_RETRY_WINDOW, FAILURE_ASK,
)
from isoxya.settings.project_resolution import (
    DEFAULT_PROJECT_RESOLUTION,
)
from isoxya.settings.success import (
    DEFAULT_SUCCESS_MAX_RESTARTS, DEFAULT_SUCCESS_RESTART_WINDOW,
    SUCCESS_END,
)
from isoxya.settings.triggers import DEFAULT_WEBHOOK_PORT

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
    # Fixed browser viewport used by coordinates and coordinate recording.
    "project_resolution": DEFAULT_PROJECT_RESOLUTION,
    # Automatic runs configured with this project.  A missing list means no
    # triggers; saved entries are normalized in ``isoxya.settings.triggers``.
    "triggers": [],
    # What the visible run does after success, and the budget for automatic
    # restarts.  0 restarts or 0 seconds means no limit for that part.
    "on_run_end_success": SUCCESS_END,
    "success_max_restarts": DEFAULT_SUCCESS_MAX_RESTARTS,
    "success_restart_window": DEFAULT_SUCCESS_RESTART_WINDOW,
    # Run-end alerts are opt-in per project for both outcomes.
    "notify_on_success": False,
    "notify_on_failure": False,
    # What a failed action does.  ``ask`` is the historical behavior: keep
    # the run paused with Retry/Skip.  See ``isoxya.settings.failure``.
    "on_run_end_fail": FAILURE_ASK,
    # How many automatic retries the Retry behavior may make, and the window
    # from the first failure in which they are allowed.  0 retries or 0
    # seconds means no limit for that part of the budget.
    "failure_max_retries": DEFAULT_FAILURE_MAX_RETRIES,
    "failure_retry_window": DEFAULT_FAILURE_RETRY_WINDOW,
    # Seconds a run started from the project manager waits for Retry or Skip
    # before it ends as failed.  0 waits until the user decides.  This applies
    # only to the Ask behavior.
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

# Application-wide presentation choices.  These are deliberately separate from
# the WebDriver template: a new project should not inherit a UI preference as
# if it were a browser setting.
DEFAULT_UI_PREFERENCES = {
    "show_variable_thumbnails": True,
    # Empty means "follow the open project's Default Selector" until the user
    # picks a type from the eyedropper's own menu.  The menu choice is a
    # capture preference, not a project setting, so it never changes actions.
    "eyedropper_selector": "",
    # Debug options add breakpoint toggles, the paused-run step toolbar, and
    # the run-report button.  They are application-wide because they are
    # presentation choices, not part of a project's automation.  A fresh
    # install starts with the cleaner non-debug interface; users can turn
    # them on in Preferences.
    "debug_options": False,
    # Closing the last window leaves Isoxya running without one, so it can
    # be brought back at once.  Off by default: closing the window quits.
    "run_in_background": False,
    # The local address for inbound webhook triggers.  The listener binds to
    # loopback only; remote services should arrive through a tunnel or proxy.
    "webhook_port": DEFAULT_WEBHOOK_PORT,
}

# Browser recording starts with the action types that are most often
# produced by ordinary navigation rather than an intentional step.  Both
# element and coordinate hovers are ignored by default.  An explicitly saved
# empty list still means "record every supported action".
DEFAULT_RECORDER_IGNORE_ACTIONS = (
    "Hover_Coordinates",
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
