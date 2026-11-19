# -*- coding: utf-8 -*-
"""Native DevTools support for the in-house WebView2 backend.

WebView2 exposes DevTools through ``ICoreWebView2::OpenDevToolsWindow``.  The
inspector therefore opens a separate native window instead of returning a GTK
widget to embed.  The browser UI checks :attr:`uses_native_window` before it
tries to dock an inspector view.
"""

import weakref

import gi

gi.require_version("Gtk", "4.0")

from gi.repository import GObject


class WebView2InspectorError(RuntimeError):
    """The native DevTools window could not be opened."""


class WebView2Inspector(GObject.Object):
    """A small inspector facade backed by WebView2's native DevTools window."""

    __gsignals__ = {
        "attach": (GObject.SignalFlags.RUN_FIRST, GObject.TYPE_NONE, ()),
        "detach": (GObject.SignalFlags.RUN_FIRST, GObject.TYPE_NONE, ()),
        "open-window": (GObject.SignalFlags.RUN_FIRST, GObject.TYPE_NONE, ()),
        "closed": (GObject.SignalFlags.RUN_FIRST, GObject.TYPE_NONE, ()),
    }

    #: The browser UI must not try to embed this inspector in a GTK pane.
    uses_native_window = True

    def __init__(self, controller):
        super().__init__()
        self._controller_ref = weakref.ref(controller)
        self._closed = False

    @property
    def controller(self):
        return self._controller_ref()

    def get_web_view(self):
        """Native DevTools has no GTK widget to embed."""
        return None

    def show(self):
        """Open (or focus) WebView2's native DevTools window."""
        controller = self.controller
        if (controller is None
                or getattr(controller, "closed", False)
                or getattr(controller, "failed", False)):
            raise WebView2InspectorError(
                "The WebView2 controller is not available.")
        self._closed = False
        controller.open_dev_tools_window()
        self.emit("open-window")

    def close(self):
        """Mark the inspector closed and notify the browser UI.

        WebView2 has no API to close the native DevTools window itself; the
        window can be closed by the user or when the controller is destroyed.
        """
        if self._closed:
            return
        self._closed = True
        self.emit("closed")


__all__ = ["WebView2Inspector", "WebView2InspectorError"]
