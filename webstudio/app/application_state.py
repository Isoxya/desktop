# -*- coding: utf-8 -*-
"""State that belongs to the application, not to the open project.

Execution limits, AI provider configuration, and interface preferences are
application-wide and shared by every run.  Browser and profile choices belong
to each project, so they are never stored or inherited here.  This module owns
the live values; the file format and defaults stay in
:mod:`webstudio.settings`.
"""

import copy

from webstudio.settings.ai_settings import load_ai_settings, save_ai_settings
from webstudio.settings.defaults import (
    DEFAULT_EXECUTION_CONFIG, DEFAULT_UI_PREFERENCES,
)
from webstudio.settings.execution import strip_app_settings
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
            webdriver_config = load_app_settings(DEFAULT_EXECUTION_CONFIG)
        if ai_config is None:
            ai_config = load_ai_settings()
        if ui_preferences is None:
            ui_preferences = load_ui_preferences()
        # Kept under the historical attribute name for callers that already
        # use it, but only execution keys survive here now.
        self.webdriver_config = strip_app_settings(
            copy.deepcopy(webdriver_config))
        self.ai_config = copy.deepcopy(ai_config)
        self.ui_preferences = copy.deepcopy(ui_preferences)
        self._apply_browser_backend_preference()

    def _apply_browser_backend_preference(self):
        """Keep backend selection in sync with the live UI preferences."""
        from webstudio.browser.backends import set_compatibility_mode
        from webstudio.settings.ui_preferences import (
            compatibility_mode_enabled,
        )
        set_compatibility_mode(
            compatibility_mode_enabled(self.ui_preferences))

    def reset_to_defaults(self):
        """Restore every live application setting to its factory default.

        The dicts are updated in place because windows, settings dialogs and
        the AI panel keep references to them.  The caller owns the file write.
        """
        from webstudio.ai.config import DEFAULT_AI_CONFIG, normalize_config

        _replace_mapping(self.webdriver_config, DEFAULT_EXECUTION_CONFIG)
        ai_config = normalize_config(DEFAULT_AI_CONFIG)
        # A key belongs in the keyring, never in the live settings mapping.
        ai_config.pop("api_key", None)
        _replace_mapping(self.ai_config, ai_config)
        _replace_mapping(self.ui_preferences, DEFAULT_UI_PREFERENCES)
        self._apply_browser_backend_preference()

    def save_webdriver_config(self, config=None):
        """Replace the application-wide execution settings and persist them.

        Browser/profile keys are project-only and are stripped here.  The live
        dict is updated in place when possible, because the settings dialog may
        still hold a reference to it.
        """
        target = self.webdriver_config if config is None else config
        _replace_mapping(self.webdriver_config,
                         strip_app_settings(target))
        return save_app_settings(self.webdriver_config)

    def save_ai_config(self, config=None):
        """Replace the AI configuration and persist it.

        A key supplied by an older caller is moved into the keyring by
        :func:`save_ai_settings`; the live configuration then keeps only the
        provider metadata.
        """
        target = self.ai_config if config is None else config
        _replace_mapping(self.ai_config, target)
        saved = save_ai_settings(self.ai_config)
        self.ai_config.pop("api_key", None)
        return saved

    def set_ui_preferences(self, preferences=None):
        """Replace the live interface preferences without writing them.

        The window applies the change immediately and coalesces the file
        write, so a burst of switch toggles costs one atomic write.
        """
        target = self.ui_preferences if preferences is None else preferences
        _replace_mapping(self.ui_preferences, target)
        self._apply_browser_backend_preference()
        return self.ui_preferences

    def persist_ui_preferences(self):
        """Write the current live interface preferences."""
        return persist_ui_preferences(self.ui_preferences)

    def save_ui_preferences(self, preferences=None):
        """Replace the interface preferences and persist them."""
        self.set_ui_preferences(preferences)
        return self.persist_ui_preferences()


def _replace_mapping(current, new):
    """Make ``current`` hold a copy of ``new``, keeping its identity."""
    if not isinstance(current, dict) or not isinstance(new, dict) \
            or current is new:
        return
    current.clear()
    current.update(copy.deepcopy(new))
