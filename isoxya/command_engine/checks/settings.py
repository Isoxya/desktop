# -*- coding: utf-8 -*-
"""Readiness checks for ``settings\\set``."""

import os
import re

from isoxya import variables as variable_module
from isoxya.browser.selection import (
    SelectionError, browser_token_for_config, resolve_browser, resolve_profile,
)
from isoxya.command_engine.checks.common import (
    project_is_locked, settings_of,
)
from isoxya.command_engine.definitions import setting_keys_for
from isoxya.projects.core.naming import (
    is_safe_project_name, strip_project_extension,
)
from isoxya.projects.core.subflows import (
    SUBFLOW_TAB_SEPARATE, normalize_subflow_resolution,
    normalize_subflow_tab_mode, normalize_subflow_tab_profile,
)
from isoxya.settings.encoding import canonical_selector
from isoxya.settings.failure import (
    normalize_failure_behavior, normalize_failure_max_retries,
    normalize_failure_retry_window, normalize_failure_wait,
)
from isoxya.settings.project_resolution import parse_project_resolution
from isoxya.settings.success import (
    normalize_notify_on_failure, normalize_notify_on_success,
    normalize_success_behavior, normalize_success_max_restarts,
    normalize_success_restart_window,
)
from isoxya.settings.triggers import TriggerError, parse_triggers_json


def _check_project_settings(provided, project, command):
    """Whether the settings written on the line are ones it can apply."""
    if project is None:
        return False

    settings = settings_of(command, provided)
    if not settings:
        return False
    allowed = set(setting_keys_for(project))
    for key, value in settings.items():
        if key not in allowed:
            return False
        if key == "lock":
            if not variable_module.parses("boolean", value):
                return False
        elif key in ("subflow_description", "subflow_inputs",
                     "subflow_input_description"):
            if key == "subflow_input_description":
                name, sep, _description = str(value or "").partition("=")
                if not sep or not name.strip().lstrip("@"):
                    return False
        elif key == "subflow_tab_mode":
            try:
                if normalize_subflow_tab_mode(value) is None:
                    return False
            except Exception:
                return False
        elif key == "subflow_tab_profile":
            try:
                if not normalize_subflow_tab_profile(value):
                    return False
            except Exception:
                return False
        elif key == "subflow_resolution":
            try:
                normalize_subflow_resolution(value)
            except Exception:
                return False
        elif key == "default_selector":
            if canonical_selector(value) is None:
                return False
        elif key == "project_resolution":
            if parse_project_resolution(value) is None:
                return False
        elif key == "on_run_end_fail":
            try:
                if normalize_failure_behavior(value, None) is None:
                    return False
            except Exception:
                return False
        elif key == "failure_max_retries":
            if normalize_failure_max_retries(value, None) is None:
                return False
        elif key == "failure_retry_window":
            if normalize_failure_retry_window(value, None) is None:
                return False
        elif key == "failure_wait":
            if normalize_failure_wait(value, None) is None:
                return False
        elif key == "on_run_end_success":
            try:
                if normalize_success_behavior(value, None) is None:
                    return False
            except Exception:
                return False
        elif key == "success_max_restarts":
            if normalize_success_max_restarts(value, None) is None:
                return False
        elif key == "success_restart_window":
            if normalize_success_restart_window(value, None) is None:
                return False
        elif key == "notify_on_success":
            if normalize_notify_on_success(value, None) is None:
                return False
        elif key == "notify_on_failure":
            if normalize_notify_on_failure(value, None) is None:
                return False
        elif key == "triggers":
            try:
                parse_triggers_json(value)
            except TriggerError:
                return False
        elif not str(value or "").strip():
            return False

    keys = set(settings)
    if project_is_locked(project) and keys != {"lock"}:
        return False

    if "subflow_inputs" in settings:
        wanted = {
            str(name).strip().lstrip("@")
            for name in re.split(r"[,\n]", str(
                settings["subflow_inputs"] or ""))
            if str(name).strip().lstrip("@")
        }
        variables = set(getattr(project, "variables", None) or {})
        if not wanted.issubset(variables):
            return False
    if "subflow_input_description" in settings:
        name = str(settings["subflow_input_description"] or "").partition("=")[0]
        variables = set(getattr(project, "variables", None) or {})
        if name.strip().lstrip("@") not in variables:
            return False

    if "project_name" in settings:
        name = strip_project_extension(str(settings["project_name"]).strip())
        if not is_safe_project_name(name):
            return False
        path = str(getattr(project, "state_file_path", "") or "")
        if path:
            target = os.path.join(os.path.dirname(path) or ".",
                                  f"{name}.isy")
            if (os.path.abspath(target) != os.path.abspath(path)
                    and os.path.exists(target)):
                return False

    if ("default_selector" in settings
            and canonical_selector(settings["default_selector"]) is None):
        return False

    if "browser" in settings:
        try:
            resolve_browser(settings["browser"])
        except SelectionError:
            return False
    if "profile" in settings:
        token = browser_token_for_config(
            getattr(project, "webdriver_config", None))
        try:
            resolve_profile(settings["profile"], token)
        except SelectionError:
            return False
    if "subflow_tab_profile" in settings:
        try:
            mode = normalize_subflow_tab_mode(
                settings.get("subflow_tab_mode",
                             getattr(project, "subflow_tab_mode", None)))
        except Exception:
            return False
        if mode != SUBFLOW_TAB_SEPARATE:
            return False
        try:
            resolve_profile(
                settings["subflow_tab_profile"],
                browser_token_for_config(
                    getattr(project, "webdriver_config", None)))
        except SelectionError:
            return False
    if "subflow_resolution" in settings:
        try:
            mode = normalize_subflow_tab_mode(
                settings.get("subflow_tab_mode",
                             getattr(project, "subflow_tab_mode", None)))
        except Exception:
            return False
        if mode != SUBFLOW_TAB_SEPARATE:
            return False
    return True


CHECKS = {
    "settings.set": _check_project_settings,
}
