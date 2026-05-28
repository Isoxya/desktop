# -*- coding: utf-8 -*-
"""Public entry points for the browser layer.

The so-called browser package must stay importable without GTK: the domain
(executor, profiles, command engine) imports it headlessly, while only the
embedded panel needs the widget toolkit.  Exports are therefore lazy.
"""

_EXPORTS = {
    "init_selenium_driver": ("webstudio.browser.external.driver", "init_selenium_driver"),
    "create_browser_sidebar_widget": (
        "webstudio.browser.ui.embedded", "create_browser_sidebar_widget"),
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
