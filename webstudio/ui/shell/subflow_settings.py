# -*- coding: utf-8 -*-
"""Settings of the subflow being edited: inputs, description, call tab."""

import copy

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

    def on_subflow_inputs_saved(self, selected):
        """Save which variables a library subflow exposes to callers.

        The subflow library is application-level state, so this writes its
        project file directly instead of going through the project command
        engine.  Normal project Configure changes keep their command path.
        """
        if not self.editing_subflow():
            return False
        previous = copy.deepcopy(getattr(self, "subflow_inputs", None))
        self.subflow_inputs = [str(name) for name in selected or []]
        if not self.save_app_state():
            self.subflow_inputs = previous
            return False
        self._refresh_subflow_library()
        return True

    def on_subflow_protected_saved(self, protected):
        """Save the reserved protection flag on a library subflow."""
        if not is_library_path(getattr(self, "state_file_path", None)):
            return False
        previous = copy.deepcopy(getattr(self, "subflow_protected", None))
        self.subflow_protected = bool(protected)
        if not self.save_app_state():
            self.subflow_protected = previous
            return False
        self._refresh_subflow_library()
        return True

    def on_subflow_description_saved(self, description):
        """Save the human-readable description of a library subflow."""
        if not self.editing_subflow():
            return False
        previous = getattr(self, "subflow_description", "")
        self.subflow_description = str(description or "").strip()
        if not self.save_app_state():
            self.subflow_description = previous
            return False
        self._refresh_subflow_library()
        return True

    def on_subflow_input_descriptions_saved(self, descriptions):
        """Save the per-input descriptions of a library subflow."""
        if not self.editing_subflow():
            return False
        previous = copy.deepcopy(
            getattr(self, "subflow_input_descriptions", {}))
        self.subflow_input_descriptions = dict(descriptions or {})
        if not self.save_app_state():
            self.subflow_input_descriptions = previous
            return False
        self._refresh_subflow_library()
        return True
