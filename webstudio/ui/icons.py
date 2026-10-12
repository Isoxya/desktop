# -*- coding: utf-8 -*-
"""Install the bundled icon theme for the UI.

The icon vocabulary lives in :mod:`webstudio.icon_names` so headless domain
modules can use it without importing the UI package.  This module only holds
the GTK-specific bootstrap and re-exports the vocabulary for UI callers.
"""

from webstudio.icon_names import (  # noqa: F401
    APP_ID,
    BRAND_ICON,
    BUNDLED_ICON_DIR,
    ICON_SUFFIX,
    Icon,
    THEME_NAME,
    THEME_ROOT,
)

_installed = False


def install_icon_theme():
    """Prepend the bundled theme and select it for this process.

    Called once after GTK has a display.  Returns ``False`` when there is no
    display (headless tools and unit tests), rather than failing startup.
    """
    global _installed
    if _installed:
        return True
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import Gdk, Gtk
    except Exception:
        return False

    display = Gdk.Display.get_default()
    if display is None:
        return False
    theme = Gtk.IconTheme.get_for_display(display)
    root = str(THEME_ROOT)
    try:
        paths = list(theme.get_search_path() or [])
    except Exception:
        paths = []
    if root not in paths:
        # GTK 4 exposes set_search_path/add_search_path.  Put the bundled
        # theme first so a system theme cannot take over these glyphs.
        try:
            if paths:
                theme.set_search_path([root, *paths])
            else:
                theme.add_search_path(root)
        except Exception:
            try:
                theme.add_search_path(root)
            except Exception:
                return False
    set_theme_name = getattr(theme, "set_theme_name", None)
    try:
        if callable(set_theme_name):
            set_theme_name(THEME_NAME)
    except Exception:
        pass
    settings = Gtk.Settings.get_default()
    if settings is not None:
        try:
            settings.set_property("gtk-icon-theme-name", THEME_NAME)
        except Exception:
            pass
    _installed = True
    return True


__all__ = [
    "APP_ID", "BRAND_ICON", "BUNDLED_ICON_DIR", "ICON_SUFFIX", "Icon",
    "THEME_NAME", "THEME_ROOT", "install_icon_theme",
]
