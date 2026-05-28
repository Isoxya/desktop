# -*- coding: utf-8 -*-
"""The application stylesheet, installed once for the window."""

from gi.repository import Gtk, Gdk

from webstudio.ui.shell.style_core import WINDOW_CSS_CORE
from webstudio.ui.shell.style_panels import WINDOW_CSS_PANELS


WINDOW_CSS = WINDOW_CSS_CORE + WINDOW_CSS_PANELS


def install_window_css():
    """Install the application stylesheet on the default display."""
    provider = Gtk.CssProvider()
    provider.load_from_data(WINDOW_CSS)
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(),
        provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
    )
