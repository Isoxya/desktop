# -*- coding: utf-8 -*-
"""The application stylesheet, installed once for the window."""

from gi.repository import Gtk, Gdk

from webstudio.platform.capabilities import IS_WINDOWS, IS_WINE
from webstudio.ui.shell.style_core import WINDOW_CSS_CORE
from webstudio.ui.shell.style_panels import WINDOW_CSS_PANELS


WINDOWS_MONO_FONT_CSS = """
            /* Wine's generic monospace family resolves to a bitmap font at
               small sizes, which makes command output blocky.  Courier New is
               scalable in Wine and on Windows. */
            button.action-id,
            .code-editor-frame textview,
            .ai-tool-detail,
            .command-syntax,
            .command-status,
            .log-console,
            .command-history-time,
            .command-history-text {
                font-family: "Courier New", "Liberation Mono", monospace;
            }
            """

WINE_WINDOW_CSS = """
            /* Wine does not blend GTK's client-side shadow, so it paints as
               an opaque black border around every window. */
            window.csd {
                box-shadow: none;
            }
            """

WINDOW_CSS = WINDOW_CSS_CORE + WINDOW_CSS_PANELS
if IS_WINDOWS:
    WINDOW_CSS += WINDOWS_MONO_FONT_CSS
if IS_WINE:
    WINDOW_CSS += WINE_WINDOW_CSS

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
