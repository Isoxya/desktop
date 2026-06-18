# -*- coding: utf-8 -*-
"""Public entry points for the action system.

Imports are lazy: the domain (registry, interpreter) must stay importable
without GTK, so importing :mod:`webstudio.actions` must not eagerly pull in the
action editor dialogs.  ``from webstudio.actions import AddActionDialog`` keeps
working through :pep:`562` module ``__getattr__``.
"""

_EXPORTS = {
    "ACTION_CATALOG": ("webstudio.actions.registry", "ACTION_CATALOG"),
    "AddActionDialog": ("webstudio.actions.ui.action_dialogs", "AddActionDialog"),
    "EditActionDialog": ("webstudio.actions.ui.action_dialogs", "EditActionDialog"),
    "AddOrEditVariableDialog": (
        "webstudio.actions.ui.variable_dialog", "AddOrEditVariableDialog"),
    "execute_actions": (
        "webstudio.actions.runtime.interpreter", "execute_actions"),
    "resolve_val": ("webstudio.actions.runtime.values", "resolve_val"),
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
    # Deliberately only names already imported: introspection such as
    # ``dir(webstudio.actions)`` must not pull GTK in as a side effect.
    return sorted(globals())
