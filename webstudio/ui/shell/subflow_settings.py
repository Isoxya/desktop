# -*- coding: utf-8 -*-
"""Call-tab settings for library subflows."""

from webstudio.project.subflows import (
    SUBFLOW_TAB_SEPARATE, is_library_path, normalize_subflow_tab_mode,
)


class WindowSubflowSettingsMixin:
    def on_subflow_tab_mode_saved(self, mode):
        """Save whether a called subflow uses the caller's tab or its own."""
        if not is_library_path(getattr(self, "state_file_path", None)):
            return False
        try:
            mode = normalize_subflow_tab_mode(mode)
        except Exception:
            return False
        if mode is None:
            return False
        previous = getattr(self, "subflow_tab_mode", None)
        self.subflow_tab_mode = mode
        if not self.save_app_state():
            self.subflow_tab_mode = previous
            return False
        self._refresh_subflow_library()
        return True

    def on_subflow_tab_profile_saved(self, profile):
        """Save the profile a separate subflow tab should use."""
        if not is_library_path(getattr(self, "state_file_path", None)):
            return False
        try:
            mode = normalize_subflow_tab_mode(getattr(
                self, "subflow_tab_mode", None))
        except Exception:
            return False
        if mode != SUBFLOW_TAB_SEPARATE:
            return False
        from webstudio.browser import profiles as browser_profiles
        from webstudio.browser.selection import SelectionError, resolve_profile

        try:
            profile = resolve_profile(profile, browser_profiles.BUILTIN_TOKEN)
        except SelectionError:
            return False
        previous = getattr(self, "subflow_tab_profile", None)
        self.subflow_tab_profile = profile
        if not self.save_app_state():
            self.subflow_tab_profile = previous
            return False
        self._refresh_subflow_library()
        return True
