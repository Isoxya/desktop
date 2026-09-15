# -*- coding: utf-8 -*-
"""Browser and profile choices for the project-settings step.

The built-in browser is the only backend, so this source offers the
built-in browser and its library profiles.
"""

from webstudio.browser.selection import browser_token_for_config
from webstudio.command_engine.language import SEPARATOR, escape_piece


def selectable_browsers():
    return [{
        "label": "Built-in Browser",
        "name": "Builtin",
        "type": "builtin",
        "app_id": "",
        "exec": "",
    }]


def current_browser(palette, choices=None):
    """The built-in browser record matching the project configuration."""
    choices = choices if choices is not None else selectable_browsers()
    config = getattr(palette, "webdriver_config", None)
    if not isinstance(config, dict):
        return None
    name = config.get("browser")
    b_type = config.get("browser_type")
    for browser in choices:
        if browser.get("name") == name and browser.get("type") == b_type:
            return browser
    return None


def browser_named(text, choices):
    """The built-in browser a label or short name identifies."""
    needle = str(text or "").strip().lower()
    if not needle:
        return None
    labels = [item for item in choices
              if str(item.get("label", "")).lower() == needle]
    if len(labels) == 1:
        return labels[0]
    names = [item for item in choices
             if str(item.get("name", "")).lower() == needle]
    return names[0] if len(names) == 1 else None


def profile_token(palette, provided, choices=None):
    from webstudio.browser import profiles as browser_profiles
    choices = choices if choices is not None else selectable_browsers()
    chosen = str(provided.get("browser") or "").strip()
    browser = (browser_named(chosen, choices) if chosen
               else current_browser(palette, choices))
    if browser is not None:
        return browser_profiles.browser_token(
            browser.get("name"), browser.get("type"))
    config = getattr(palette, "webdriver_config", None)
    if not isinstance(config, dict):
        return browser_profiles.BUILTIN_TOKEN
    return browser_token_for_config(config)


def browser_value_entries(palette, key, value, more):
    """Browsers as ``key=<label>`` entries."""
    needle = str(value or "").strip().lower()
    choices = selectable_browsers()
    current = current_browser(palette, choices)
    entries = []
    for browser in choices:
        label = str(browser.get("label") or "")
        if needle and needle not in label.lower():
            continue
        detail = f"Browser: {label}"
        if browser is current:
            detail += " · now"
        entries.append((label, detail,
                        f"{key}={escape_piece(label)}{SEPARATOR}"))
    return entries


def profile_value_entries(palette, key, value, more, provided=None):
    """Profiles of the selected browser as ``key=<name>`` entries."""
    from webstudio.browser import profiles as browser_profiles
    needle = str(value or "").strip().lower()
    token = profile_token(palette, provided or {})
    names = [record["name"]
             for record in browser_profiles.list_profile_choices(token)]
    if browser_profiles.DEFAULT_PROFILE not in names:
        # Keep the permanent Incognito entry on top; Default follows it.
        index = (1 if names and browser_profiles.is_incognito(names[0])
                 else 0)
        names.insert(index, browser_profiles.DEFAULT_PROFILE)
    config = getattr(palette, "webdriver_config", None)
    if not isinstance(config, dict):
        config = {}
    profile_key = ("builtin_profile"
                   if token == browser_profiles.BUILTIN_TOKEN
                   else "profile")
    current = str(config.get(profile_key)
                  or browser_profiles.DEFAULT_PROFILE)
    entries = []
    for name in names:
        if needle and needle not in name.lower():
            continue
        detail = f"Profile: {name}"
        if name == current:
            detail += " · now"
        entries.append((name, detail,
                        f"{key}={escape_piece(name)}{SEPARATOR}"))
    return entries
