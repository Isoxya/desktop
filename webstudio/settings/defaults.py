# -*- coding: utf-8 -*-
"""The defaults a new project and a new installation start from."""

import os

DEFAULT_VARIABLES = {
    "status": "active",
    "count": 10,
    "is_logged_in": True,
    "target_url": "https://duckduckgo.com",
    "tags": ["web", "automation", "test"],
    "user_profile": {"name": "Alice", "role": "admin"},
}

DEFAULT_WEBDRIVER_CONFIG = {
    "browser": "Chrome",
    "browser_type": "system",
    "browser_app_id": "com.google.Chrome",
    "browser_exec": "google-chrome",
    "profile": "Default",
    "default_selector": "XPath",
    # Safety limits for long-running workflows.  0 means unlimited for both.
    "max_loop_iterations": 10000,
    "run_timeout": 0,
    # Durable recovery is opt-in: a journal is written after each action only
    # when the project asks for it.
    "run_journal": False,
}

# Application-wide presentation choices.  These are deliberately separate from
# the WebDriver template: a new project should not inherit a UI preference as
# if it were a browser setting.
DEFAULT_UI_PREFERENCES = {
    "show_variable_thumbnails": True,
}

# The selectors a project may use by default.  The action catalog offers more
# locator strategies, but the project setting deliberately keeps this short.
DEFAULT_SELECTORS = (
    "XPath", "CSS Selector", "ID", "Class Name", "Name", "Tag Name",
)

DEFAULT_STATE_FILE_PATH = os.path.expanduser(
    "~/.config/webstudio/projects/default_project.webstudio")

# Application-wide settings live next to the projects.  They are the template
# a brand-new project starts from: editing *Project Settings* only touches the
# open project, while *Configuration & Settings* edits these app-wide defaults.
APP_SETTINGS_PATH = os.path.expanduser(
    "~/.config/webstudio/app_settings.json")
