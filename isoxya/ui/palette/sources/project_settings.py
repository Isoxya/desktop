# -*- coding: utf-8 -*-
"""Project settings and their values for the palette."""

from isoxya.command_engine.definitions import (
    setting_keys_for, setting_labels_for,
)
from isoxya.command_engine.language import SEPARATOR, escape_piece
from isoxya.ui.palette.sources import browser
from isoxya.projects.core.subflows import (
    SUBFLOW_TAB_MODE_LABELS, SUBFLOW_TAB_MODES, SUBFLOW_TAB_SAME,
    input_names, normalize_subflow_resolution, normalize_subflow_tab_mode,
)
from isoxya.settings.defaults import DEFAULT_SELECTORS
from isoxya.settings.failure import (
    FAILURE_BEHAVIORS, FAILURE_LABELS, failure_behavior, failure_max_retries,
    failure_retry_window, failure_wait,
)
from isoxya.settings.project_resolution import project_resolution_text
from isoxya.settings.success import (
    SUCCESS_BEHAVIORS, SUCCESS_LABELS, notify_on_failure, notify_on_success,
    success_behavior, success_max_restarts, success_restart_window,
)


def current_project_setting(palette, key, choices=None):
    config = getattr(palette, "webdriver_config", None)
    if not isinstance(config, dict):
        config = {}
    if key == "project_name":
        getter = getattr(palette, "project_name", None)
        return str(getter() or "") if callable(getter) else ""
    if key == "browser":
        selected = browser.current_browser(palette, choices)
        return (str(selected.get("label") or "") if selected
                else str(config.get("browser") or ""))
    if key == "profile":
        from isoxya.browser import profiles as browser_profiles
        token = browser.profile_token(palette, {}, choices)
        profile_key = ("builtin_profile"
                       if token == browser_profiles.BUILTIN_TOKEN
                       else "profile")
        return str(config.get(profile_key)
                   or browser_profiles.DEFAULT_PROFILE)
    if key == "lock":
        checker = getattr(palette, "edits_locked", None)
        locked = (bool(checker()) if callable(checker)
                  else bool(getattr(palette, "project_locked", False)))
        return "true" if locked else "false"
    if key == "default_selector":
        return str(config.get("default_selector")
                   or DEFAULT_SELECTORS[0])
    if key == "project_resolution":
        return project_resolution_text(config)
    if key == "on_run_end_fail":
        return failure_behavior(config)
    if key == "failure_max_retries":
        return str(failure_max_retries(config))
    if key == "failure_retry_window":
        return str(failure_retry_window(config))
    if key == "failure_wait":
        return str(failure_wait(config))
    if key == "on_run_end_success":
        return success_behavior(config)
    if key == "success_max_restarts":
        return str(success_max_restarts(config))
    if key == "success_restart_window":
        return str(success_restart_window(config))
    if key == "notify_on_success":
        return "true" if notify_on_success(config) else "false"
    if key == "notify_on_failure":
        return "true" if notify_on_failure(config) else "false"
    if key == "subflow_description":
        return str(getattr(palette, "subflow_description", "") or "")
    if key == "subflow_inputs":
        return ", ".join(input_names({
            "variables": getattr(palette, "variables", None) or {},
            "subflow_inputs": getattr(palette, "subflow_inputs", None),
        }))
    if key == "subflow_tab_mode":
        try:
            mode = normalize_subflow_tab_mode(getattr(
                palette, "subflow_tab_mode", None))
        except Exception:
            mode = None
        return mode or SUBFLOW_TAB_SAME
    if key == "subflow_tab_profile":
        from isoxya.browser import profiles as browser_profiles
        return str(getattr(palette, "subflow_tab_profile", None)
                   or browser_profiles.DEFAULT_PROFILE)
    if key == "subflow_resolution":
        try:
            resolution = normalize_subflow_resolution(getattr(
                palette, "subflow_resolution", None))
        except Exception:
            resolution = None
        return resolution or project_resolution_text(config)
    return ""


def project_setting_key_entries(palette, typing):
    """The project settings a ``settings\\set`` line can change."""
    needle = str(typing or "").strip().lower()
    labels = setting_labels_for(palette)
    keys = [key for key in setting_keys_for(palette)
            if not needle or needle in key.lower()
            or needle in labels.get(key, key).lower()]
    choices = (browser.selectable_browsers()
               if any(key in ("browser", "profile") for key in keys)
               else None)
    entries = []
    for key in keys:
        label = labels.get(key, key)
        current = current_project_setting(palette, key, choices)
        detail = label
        if current:
            detail += f" (now: {current})"
        entries.append((f"{key}=", detail, f"{key}="))
    return entries


def project_setting_value_entries(palette, provided, key, value, more):
    """The values one project setting accepts."""
    needle = str(value or "").strip().lower()
    key = str(key)

    def entry(option, detail):
        return (str(option), detail,
                f"{key}={escape_piece(str(option))}{SEPARATOR}")

    if key == "project_name":
        return []

    if key == "browser":
        return browser.browser_value_entries(palette, key, value, more)

    if key == "profile":
        return browser.profile_value_entries(
            palette, key, value, more, provided=provided)

    if key == "lock":
        current = current_project_setting(palette, key)
        return [entry(option,
                      f"Lock editing: {option}"
                      + (" · now" if option == current else ""))
                for option in ("true", "false")
                if needle in option]

    if key == "default_selector":
        current = current_project_setting(palette, key)
        return [entry(option,
                      f"Default selector: {option}"
                      + (" · now" if option == current else ""))
                for option in DEFAULT_SELECTORS
                if needle in option.lower()]

    if key == "on_run_end_fail":
        current = current_project_setting(palette, key)
        entries = []
        for behavior in FAILURE_BEHAVIORS:
            label = FAILURE_LABELS[behavior]
            if needle and (needle not in behavior.lower()
                           and needle not in label.lower()):
                continue
            detail = f"On run end fail: {label}"
            if behavior == current:
                detail += " · now"
            entries.append((behavior, detail,
                            f"{key}={escape_piece(behavior)}{SEPARATOR}"))
        return entries

    if key == "on_run_end_success":
        current = current_project_setting(palette, key)
        entries = []
        for behavior in SUCCESS_BEHAVIORS:
            label = SUCCESS_LABELS[behavior]
            if needle and (needle not in behavior.lower()
                           and needle not in label.lower()):
                continue
            detail = f"On run end success: {label}"
            if behavior == current:
                detail += " · now"
            entries.append((behavior, detail,
                            f"{key}={escape_piece(behavior)}{SEPARATOR}"))
        return entries

    if key in ("notify_on_success", "notify_on_failure"):
        current = current_project_setting(palette, key)
        label = ("Notify on success" if key == "notify_on_success"
                 else "Notify on failure")
        return [entry(option,
                      f"{label}: {option}"
                      + (" · now" if option == current else ""))
                for option in ("true", "false")
                if needle in option]

    if key == "subflow_inputs":
        variables = getattr(palette, "variables", None) or {}
        return [(str(name), "Expose this variable",
                 f"{key}={escape_piece(str(name))}{SEPARATOR}")
                for name in variables if needle in str(name).lower()]

    if key == "subflow_input_description":
        variables = getattr(palette, "variables", None) or {}
        return [(str(name), "Describe this input",
                 f"{key}={escape_piece(str(name))}=")
                for name in variables if needle in str(name).lower()]

    if key == "subflow_tab_mode":
        current = current_project_setting(palette, key)
        entries = []
        for mode in SUBFLOW_TAB_MODES:
            label = SUBFLOW_TAB_MODE_LABELS[mode]
            if needle and (needle not in mode.lower()
                           and needle not in label.lower()):
                continue
            detail = f"Call tab: {label}"
            if mode == current:
                detail += " · now"
            entries.append((mode, detail,
                            f"{key}={escape_piece(mode)}{SEPARATOR}"))
        return entries

    if key == "subflow_tab_profile":
        from isoxya.browser import profiles as browser_profiles
        names = [record["name"]
                 for record in browser_profiles.list_profile_choices(
                     browser_profiles.BUILTIN_TOKEN)]
        if browser_profiles.DEFAULT_PROFILE not in names:
            index = (1 if names and browser_profiles.is_incognito(names[0])
                     else 0)
            names.insert(index, browser_profiles.DEFAULT_PROFILE)
        current = current_project_setting(palette, key)
        entries = []
        for name in names:
            if needle and needle not in name.lower():
                continue
            detail = f"Separate tab profile: {name}"
            if name == current:
                detail += " · now"
            entries.append((name, detail,
                            f"{key}={escape_piece(name)}{SEPARATOR}"))
        return entries

    return []
