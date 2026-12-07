# -*- coding: utf-8 -*-
"""What identifies the built-in browser.

These constants are shared by the browser drivers, the profile library and
the settings UI.  They live here rather than in ``builtin`` so ``profiles``
does not have to import a browser module (and a GTK stack) just to name a
token.
"""

BROWSER_LABEL = "Built-in Browser"
BROWSER_NAME = "Builtin"
BROWSER_TYPE = "builtin"

# Token of the built-in browser in profile file names and settings.
BUILTIN_TOKEN = "isoxya"


def is_builtin_config(config):
    """True when the webdriver config selects the embedded browser."""
    if not isinstance(config, dict):
        return False
    if str(config.get("browser_type", "")).strip().lower() == BROWSER_TYPE:
        return True
    return str(config.get("browser", "")).strip().lower() == BROWSER_NAME.lower()


def normalize_project_config(config):
    """Return project browser settings in their current built-in form.

    Browsers and profiles are chosen by the open project; only the embedded
    browser is supported, so external values fall back to the built-in ones.
    """
    from isoxya.settings.defaults import (
        DEFAULT_PROJECT_CONFIG, DEFAULT_SELECTORS,
    )
    from isoxya.settings.failure import (
        normalize_failure_behavior, normalize_failure_max_retries,
        normalize_failure_retry_window, normalize_failure_wait,
    )
    from isoxya.settings.project_resolution import (
        normalize_project_resolution,
    )
    from isoxya.settings.success import (
        normalize_notify_on_failure, normalize_notify_on_success,
        normalize_success_behavior, normalize_success_max_restarts,
        normalize_success_restart_window,
    )
    from isoxya.settings.triggers import normalize_triggers

    cleaned = dict(config) if isinstance(config, dict) else {}
    cleaned["browser"] = BROWSER_NAME
    cleaned["browser_type"] = BROWSER_TYPE

    profile = str(cleaned.get("builtin_profile") or "").strip()
    fallback_profile = str(DEFAULT_PROJECT_CONFIG["builtin_profile"])
    cleaned["builtin_profile"] = profile or fallback_profile

    selector = str(cleaned.get("default_selector") or "").strip()
    fallback_selector = str(DEFAULT_PROJECT_CONFIG["default_selector"])
    for option in DEFAULT_SELECTORS:
        if selector.lower() == str(option).lower():
            cleaned["default_selector"] = option
            break
    else:
        cleaned["default_selector"] = fallback_selector

    cleaned["project_resolution"] = normalize_project_resolution(
        cleaned.get("project_resolution"),
        DEFAULT_PROJECT_CONFIG["project_resolution"])

    cleaned["on_run_end_fail"] = normalize_failure_behavior(
        cleaned.get("on_run_end_fail"),
        DEFAULT_PROJECT_CONFIG["on_run_end_fail"])
    cleaned["failure_max_retries"] = normalize_failure_max_retries(
        cleaned.get("failure_max_retries"),
        DEFAULT_PROJECT_CONFIG["failure_max_retries"])
    cleaned["failure_retry_window"] = normalize_failure_retry_window(
        cleaned.get("failure_retry_window"),
        DEFAULT_PROJECT_CONFIG["failure_retry_window"])
    cleaned["failure_wait"] = normalize_failure_wait(
        cleaned.get("failure_wait"), DEFAULT_PROJECT_CONFIG["failure_wait"])
    cleaned["on_run_end_success"] = normalize_success_behavior(
        cleaned.get("on_run_end_success"),
        DEFAULT_PROJECT_CONFIG["on_run_end_success"])
    cleaned["success_max_restarts"] = normalize_success_max_restarts(
        cleaned.get("success_max_restarts"),
        DEFAULT_PROJECT_CONFIG["success_max_restarts"])
    cleaned["success_restart_window"] = normalize_success_restart_window(
        cleaned.get("success_restart_window"),
        DEFAULT_PROJECT_CONFIG["success_restart_window"])
    cleaned["notify_on_success"] = normalize_notify_on_success(
        cleaned.get("notify_on_success"),
        DEFAULT_PROJECT_CONFIG["notify_on_success"])
    cleaned["notify_on_failure"] = normalize_notify_on_failure(
        cleaned.get("notify_on_failure"),
        DEFAULT_PROJECT_CONFIG["notify_on_failure"])
    cleaned["triggers"] = normalize_triggers(
        cleaned.get("triggers"), strict=False)
    return cleaned
