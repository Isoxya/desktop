# -*- coding: utf-8 -*-
"""Browser and profile name resolution.

The built-in browser is the only backend, so every browser name resolves to
the built-in browser and every profile name resolves to a profile in the
built-in library.
"""


class SelectionError(ValueError):
    """A browser or profile name that does not identify one choice."""


def browser_choices():
    """The only browser a project can choose: the built-in browser."""
    return [{
        "label": "Built-in Browser",
        "name": "Builtin",
        "type": "builtin",
        "app_id": "",
        "exec": "",
    }]


def resolve_browser(value):
    """The built-in browser record named by a label or name."""
    text = str(value or "").strip()
    lowered = text.lower()
    if lowered in ("builtin", "built-in browser", "webstudio"):
        return browser_choices()[0]
    raise SelectionError(
        f"There is no installed browser called \"{text}\". "
        f"Choose one of: Built-in Browser.")


def profile_names(token):
    """The profile names a project may select, with Default available."""
    from webstudio.browser import profiles as browser_profiles
    names = [record["name"]
             for record in browser_profiles.list_profile_choices(token)]
    if browser_profiles.DEFAULT_PROFILE not in names:
        # Keep the permanent Incognito entry on top; Default follows it.
        index = 1 if names and browser_profiles.is_incognito(names[0]) else 0
        names.insert(index, browser_profiles.DEFAULT_PROFILE)
    return names


def resolve_profile(value, token):
    """A profile name for that browser token, spelled as the library has it."""
    text = str(value or "").strip()
    if not text:
        raise SelectionError("Name a browser profile to select.")
    names = profile_names(token)
    for name in names:
        if name.lower() == text.lower():
            return name
    raise SelectionError(
        f"There is no profile called \"{text}\" for this browser. "
        f"Choose one of: {', '.join(names)}.")


def browser_token_for_config(config):
    """The profile-library token of a project configuration."""
    return "webstudio"
