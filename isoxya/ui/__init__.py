# -*- coding: utf-8 -*-
"""Public entry points for the UI layer.

Nothing in the domain may import this package; it is also lazy so that
``dir(isoxya.ui)`` or test discovery cannot construct GTK objects as a
side effect.
"""

_EXPORTS = {
    "ProjectsDialog": ("isoxya.projects.ui.manager", "ProjectsDialog"),
    "UserPromptDialog": ("isoxya.actions.ui.user_prompt", "UserPromptDialog"),
    "KeyboardShortcutsDialog": (
        "isoxya.settings.ui.pages.shortcuts", "KeyboardShortcutsDialog"),
    "WebDriverConfigDialog": (
        "isoxya.settings.ui.forms.browser_profile", "WebDriverConfigDialog"),
    "populate_action_level": (
        "isoxya.ui.editor.actions", "populate_action_level"),
    "populate_var_level": (
        "isoxya.ui.editor.variables", "populate_var_level"),
}

__all__ = list(_EXPORTS)


def __getattr__(name):
    try:
        module_name, attribute = _EXPORTS[name]
    except KeyError:
        raise AttributeError(
            f"module {__name__!r} has no attribute {name!r}") from None
    from importlib import import_module

    value = getattr(import_module(module_name), attribute)
    globals()[name] = value
    return value


def __dir__():
    return sorted(globals())
