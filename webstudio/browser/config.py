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
BUILTIN_TOKEN = "webstudio"


def is_builtin_config(config):
    """True when the webdriver config selects the embedded browser."""
    if not isinstance(config, dict):
        return False
    if str(config.get("browser_type", "")).strip().lower() == BROWSER_TYPE:
        return True
    return str(config.get("browser", "")).strip().lower() == BROWSER_NAME.lower()


def normalize_project_config(config):
    """Return project browser settings in their current built-in form.

    Projects created before the built-in browser became the only backend may
    still name Chrome, Firefox, a Flatpak application, or a profile directory.
    Those choices have no supported equivalent: the project keeps working, but
    it now opens in the embedded browser.  Unknown external-only fields are
    dropped instead of being carried forward forever.
    """
    from webstudio.settings.defaults import (
        DEFAULT_PROJECT_CONFIG, DEFAULT_SELECTORS,
    )
    from webstudio.settings.failure import (
        normalize_failure_behavior, normalize_failure_wait,
    )

    cleaned = dict(config) if isinstance(config, dict) else {}
    for key in ("profile", "browser_app_id", "browser_exec"):
        cleaned.pop(key, None)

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

    cleaned["on_run_end_fail"] = normalize_failure_behavior(
        cleaned.get("on_run_end_fail"),
        DEFAULT_PROJECT_CONFIG["on_run_end_fail"])
    cleaned["failure_wait"] = normalize_failure_wait(
        cleaned.get("failure_wait"), DEFAULT_PROJECT_CONFIG["failure_wait"])
    return cleaned
