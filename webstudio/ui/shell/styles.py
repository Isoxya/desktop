# -*- coding: utf-8 -*-
"""The application stylesheet, installed once for the window."""

from gi.repository import Gtk, Gdk

from webstudio.ui.shell.style_core import WINDOW_CSS_CORE
from webstudio.ui.shell.style_panels import WINDOW_CSS_PANELS


WINDOW_CSS = WINDOW_CSS_CORE + WINDOW_CSS_PANELS

_CSS_INSTALLED = False


def install_window_css():
    """Install the application stylesheet on the default display.

    Idempotent: the startup project manager and the deferred editor build
    both need the stylesheet, but adding the same provider twice wastes work.
    """
    global _CSS_INSTALLED
    if _CSS_INSTALLED:
        return
    display = Gdk.Display.get_default()
    if display is None:
        # Activation without a display cannot build a window anyway, but it
        # should fail in the GUI layer rather than raising while the
        # stylesheet is installed.
        return
    provider = Gtk.CssProvider()
    provider.load_from_data(WINDOW_CSS)
    Gtk.StyleContext.add_provider_for_display(
        display,
        provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
    )
    _CSS_INSTALLED = True
