# -*- coding: utf-8 -*-
"""Readiness checks for ``settings\\set``."""

import os

from webstudio import variables as variable_module
from webstudio.browser.selection import (
    SelectionError, browser_token_for_config, resolve_browser, resolve_profile,
)
from webstudio.command_engine.checks.common import (
    project_is_locked, settings_of,
)
from webstudio.command_engine.definitions import PROJECT_SETTING_KEYS
from webstudio.project.naming import (
    is_safe_project_name, strip_project_extension,
)
from webstudio.settings.encoding import canonical_selector


def _check_project_settings(provided, project, command):
    """Whether the settings written on the line are ones it can apply."""
    if project is None:
        return False

    settings = settings_of(command, provided)
    if not settings:
        return False
    for key, value in settings.items():
        if key not in PROJECT_SETTING_KEYS:
            return False
        if key == "lock":
            if not variable_module.parses("boolean", value):
                return False
        elif not str(value or "").strip():
            return False

    keys = set(settings)
    if project_is_locked(project) and keys != {"lock"}:
        return False

    if "project_name" in settings:
        name = strip_project_extension(str(settings["project_name"]).strip())
        if not is_safe_project_name(name):
            return False
        path = str(getattr(project, "state_file_path", "") or "")
        if path:
            target = os.path.join(os.path.dirname(path) or ".",
                                  f"{name}.webstudio")
            if (os.path.abspath(target) != os.path.abspath(path)
                    and os.path.exists(target)):
                return False

    if ("verbose_logging" in settings
            and not variable_module.parses("boolean",
                                           settings["verbose_logging"])):
        return False
    if ("default_selector" in settings
            and canonical_selector(settings["default_selector"]) is None):
        return False
    for key in ("max_loop_iterations", "run_timeout"):
        if key in settings:
            try:
                if int(str(settings[key]).strip()) < 0:
                    return False
            except (TypeError, ValueError):
                return False

    if "browser" in settings:
        try:
            browser = resolve_browser(settings["browser"])
        except SelectionError:
            return False
        token = browser_token_for_config({
            "browser": browser.get("name"),
            "browser_type": browser.get("type"),
        })
    else:
        token = browser_token_for_config(
            getattr(project, "webdriver_config", None))
    if "profile" in settings:
        try:
            resolve_profile(settings["profile"], token)
        except SelectionError:
            return False
    return True


CHECKS = {
    "settings.set": _check_project_settings,
}
