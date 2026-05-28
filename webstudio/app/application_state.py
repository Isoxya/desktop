# -*- coding: utf-8 -*-
"""State that belongs to the application, not to the open project.

The WebDriver template, AI provider configuration, and interface preferences
are application-wide: they are what a new project starts from, and editing
them must never change the project that is currently open.  This module owns
the live values; the file format and the defaults stay in
:mod:`webstudio.settings`.
"""

import copy

from webstudio.settings.ai_settings import load_ai_settings, save_ai_settings
from webstudio.settings.defaults import DEFAULT_WEBDRIVER_CONFIG
from webstudio.settings.storage import load_app_settings, save_app_settings
from webstudio.settings.ui_preferences import (
    load_ui_preferences,
    save_ui_preferences as persist_ui_preferences,
)


class ApplicationState:
    """The application-wide settings, loaded once and saved on change."""

    def __init__(self, webdriver_config=None, ai_config=None,
                 ui_preferences=None):
        if webdriver_config is None:
            webdriver_config = load_app_settings(DEFAULT_WEBDRIVER_CONFIG)
        if ai_config is None:
            ai_config = load_ai_settings()
        if ui_preferences is None:
            ui_preferences = load_ui_preferences()
        self.webdriver_config = copy.deepcopy(webdriver_config)
        self.ai_config = copy.deepcopy(ai_config)
        self.ui_preferences = copy.deepcopy(ui_preferences)

    def save_webdriver_config(self, config=None):
        """Replace the WebDriver template and persist it.

        The live dict is updated in place when possible, because the settings
        dialog may still hold a reference to it.
        """
        target = self.webdriver_config if config is None else config
        _replace_mapping(self.webdriver_config, target)
        return save_app_settings(self.webdriver_config)

    def save_ai_config(self, config=None):
        """Replace the AI configuration and persist it."""
        target = self.ai_config if config is None else config
        _replace_mapping(self.ai_config, target)
        return save_ai_settings(self.ai_config)

    def save_ui_preferences(self, preferences=None):
        """Replace the interface preferences and persist them."""
        target = self.ui_preferences if preferences is None else preferences
        _replace_mapping(self.ui_preferences, target)
        return persist_ui_preferences(self.ui_preferences)


def _replace_mapping(current, new):
    """Make ``current`` hold a copy of ``new``, keeping its identity."""
    if not isinstance(current, dict) or not isinstance(new, dict) \
            or current is new:
        return
    current.clear()
    current.update(copy.deepcopy(new))
