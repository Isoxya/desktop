# -*- coding: utf-8 -*-
"""Choosing an installed browser or one of its profile names.

The project settings, the command palette and the command engine all resolve
browser names the same way.  Profile storage itself stays in
:mod:`webstudio.browser.profiles`.
"""


class SelectionError(ValueError):
    """A browser or profile name that does not identify one choice."""


def browser_choices():
    """Every browser a project can choose, with the built-in one first."""
    from webstudio.browser import profiles as browser_profiles
    return browser_profiles.selectable_browsers()


def resolve_browser(value):
    """An installed browser record named by a label or, if unique, a name."""
    text = str(value or "").strip()
    if not text:
        raise SelectionError("Name a browser to select.")
    choices = browser_choices()
    lowered = text.lower()
    labels = [item for item in choices
              if str(item.get("label", "")).lower() == lowered]
    if len(labels) == 1:
        return labels[0]
    names = [item for item in choices
             if str(item.get("name", "")).lower() == lowered]
    if len(names) == 1:
        return names[0]
    if len(labels) > 1 or len(names) > 1:
        options = ", ".join(str(item.get("label", ""))
                            for item in (labels or names))
        raise SelectionError(
            f"More than one browser is called \"{text}\": {options}.")
    options = ", ".join(str(item.get("label", "")) for item in choices)
    raise SelectionError(
        f"There is no installed browser called \"{text}\". "
        f"Choose one of: {options}.")


def profile_names(token):
    """The profile names a project may select, with Default available."""
    from webstudio.browser import profiles as browser_profiles
    names = [record["name"]
             for record in browser_profiles.list_library_profiles(token)]
    if browser_profiles.DEFAULT_PROFILE not in names:
        names.insert(0, browser_profiles.DEFAULT_PROFILE)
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
    from webstudio.browser import profiles as browser_profiles
    config = config if isinstance(config, dict) else {}
    return browser_profiles.browser_token(
        config.get("browser"), config.get("browser_type"))
