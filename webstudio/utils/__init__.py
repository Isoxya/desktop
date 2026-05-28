# -*- coding: utf-8 -*-
"""Small, dependency-free helpers used across the application.

The modules are imported directly (``webstudio.utils.files`` and friends);
the two host helpers stay available from the package for existing callers.
"""

_EXPORTS = {
    "find_executable": ("webstudio.utils.host", "find_executable"),
    "create_host_browser_wrapper": (
        "webstudio.utils.host", "create_host_browser_wrapper"),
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
