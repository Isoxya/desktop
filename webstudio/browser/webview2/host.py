# -*- coding: utf-8 -*-
"""GTK host widget for a WebView2 controller.

GTK4 does not expose ``Gdk.Win32Surface`` through PyGObject on MSYS2, so the
Win32 handle is read from the GDK surface pointer and
``gdk_win32_surface_get_handle``.  The controller itself is injected: the host
owns the widget, HWND, bounds, focus and teardown, while the binding module
owns COM.
"""

import ctypes
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import GObject, Gtk

from webstudio.browser.webview2 import binding_available
from webstudio.browser.webview2.events import LoadEvent
from webstudio.browser.webview2.runtime import find_runtime


class WebView2HostError(RuntimeError):
    """The GTK host or the Win32 surface could not be prepared."""


class _HostSettings:
    def __init__(self):
        self.developer_extras = False

    def set_enable_developer_extras(self, enabled):
        self.developer_extras = bool(enabled)


def _load_gtk_dll():
    if sys.platform != "win32":
        raise WebView2HostError(
            "Win32 surface handles are only available on Windows.")
    last_error = None
    for name in ("libgtk-4-1.dll", "gtk-4-1.dll"):
        try:
            return ctypes.WinDLL(name)
        except OSError as exc:
            last_error = exc
    raise WebView2HostError(
        f"Could not load libgtk-4-1.dll: {last_error}")


def _surface_pointer(surface):
    capsule = getattr(surface, "__gpointer__", None)
    if capsule is None:
        raise WebView2HostError(
            "The GDK surface does not expose its native pointer.")
    pyapi = ctypes.pythonapi
    pyapi.PyCapsule_GetName.restype = ctypes.c_char_p
    pyapi.PyCapsule_GetName.argtypes = [ctypes.py_object]
    pyapi.PyCapsule_GetPointer.restype = ctypes.c_void_p
    pyapi.PyCapsule_GetPointer.argtypes = [
        ctypes.py_object, ctypes.c_char_p]
    name = pyapi.PyCapsule_GetName(capsule)
    pointer = pyapi.PyCapsule_GetPointer(capsule, name)
    if not pointer:
        raise WebView2HostError("Could not read the GDK surface pointer.")
    return pointer


def surface_handle(surface):
    """The Win32 ``HWND`` behind a ``Gdk.Surface``."""
    if surface is None:
        raise WebView2HostError("The widget has no GDK surface yet.")

    # Newer PyGObject builds may expose the Win32 surface type directly.
    try:
        from gi.repository import Gdk
        win32_surface = getattr(Gdk, "Win32Surface", None)
        if win32_surface is not None:
            handle = win32_surface.get_handle(surface)
            if handle:
                return int(handle)
    except Exception:
        pass

    pointer = _surface_pointer(surface)
    gtk = _load_gtk_dll()
    try:
        get_handle = gtk.gdk_win32_surface_get_handle
    except AttributeError as exc:
        raise WebView2HostError(
            "libgtk-4-1.dll does not export "
            "gdk_win32_surface_get_handle.") from exc
    get_handle.restype = ctypes.c_void_p
    get_handle.argtypes = [ctypes.c_void_p]
    handle = get_handle(pointer)
    if not handle:
        raise WebView2HostError("GDK returned a null HWND.")
    return int(handle)


def widget_handle(widget):
    """The toplevel Win32 ``HWND`` of a realized GTK widget."""
    native = widget.get_native() if widget is not None else None
    surface = native.get_surface() if native is not None else None
    return surface_handle(surface)


def widget_bounds(widget, target=None):
    """``(x, y, width, height)`` of ``widget`` in ``target`` coordinates."""
    if widget is None:
        return (0, 0, 0, 0)
    target = target or widget.get_native()
    if target is None:
        return (0, 0, widget.get_width(), widget.get_height())
    try:
        ok, rect = widget.compute_bounds(target)
    except Exception:
        return (0, 0, widget.get_width(), widget.get_height())
    if not ok:
        return (0, 0, widget.get_width(), widget.get_height())
    return (
        int(round(rect.get_x())),
        int(round(rect.get_y())),
        int(round(rect.get_width())),
        int(round(rect.get_height())),
    )


def _default_controller_factory(hwnd, bounds, scale, profile_name, host):
    if find_runtime() is None:
        raise WebView2HostError(
            "Microsoft Edge WebView2 Runtime is not installed.")
    if not binding_available():
        raise WebView2HostError(
            "The WebView2 controller binding is not available.")
    from webstudio.browser.webview2.controller import create_controller_async
    return create_controller_async(
        hwnd,
        profile_name,
        on_ready=host.attach_controller,
        on_error=lambda error: host.show_error(str(error)),
        on_title_changed=host.set_title,
        on_source_changed=host.set_uri,
        on_load_event=host.emit_load_event,
    )


class WebView2Host(Gtk.Box):
    """A GTK widget that owns a WebView2 controller and its Win32 bounds."""

    __gsignals__ = {
        "load-changed": (
            GObject.SignalFlags.RUN_FIRST, None, (int,)),
    }

    uri = GObject.Property(type=str, default="")
    title = GObject.Property(type=str, default="")

    def __init__(self, controller_factory=None, profile_name=None, **kwargs):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, **kwargs)
        self._area = Gtk.DrawingArea()
        self._area.set_hexpand(True)
        self._area.set_vexpand(True)
        self.append(self._area)

        self._controller = None
        self._controller_request = None
        self._controller_factory = (
            controller_factory or _default_controller_factory)
        self._profile_name = str(profile_name or "Default")
        self._settings = _HostSettings()
        self._pending_uri = ""
        self._error_label = None

        self._area.set_focusable(True)
        focus_controller = Gtk.EventControllerFocus()
        focus_controller.connect("enter", self._on_focus_enter)
        self._area.add_controller(focus_controller)

        self._area.connect("realize", self._on_realize)
        self._area.connect("unrealize", self._on_unrealize)
        self._area.connect("resize", self._on_resize)
        self._area.connect("notify::scale-factor", self._on_scale_changed)
        self.connect("destroy", self._on_destroy)

    # -- controller lifecycle --------------------------------------------- #
    def _on_realize(self, _area):
        if self._controller is not None:
            return
        try:
            hwnd = widget_handle(self._area)
            bounds = widget_bounds(self._area)
            scale = self._area.get_scale_factor()
            controller = self._controller_factory(
                hwnd, bounds, scale, self._profile_name, self)
        except Exception as exc:
            self._show_error(str(exc))
            return
        if controller is not None:
            if hasattr(controller, "set_bounds"):
                self.attach_controller(controller)
            else:
                self._controller_request = controller

    def attach_controller(self, controller):
        """Attach a controller created synchronously or asynchronously."""
        if self._controller is not None:
            close = getattr(controller, "close", None)
            if callable(close):
                close()
            return
        self._controller = controller
        if self._pending_uri:
            self._navigate(self._pending_uri)
        self._update_bounds()

    def _on_unrealize(self, _area):
        self._close_controller()

    def _on_destroy(self, _widget):
        self._close_controller()

    def _on_resize(self, _widget, _width, _height):
        self._update_bounds()

    def _on_scale_changed(self, _widget, _pspec):
        self._update_bounds()

    def _on_focus_enter(self, _controller):
        self.focus()

    def _update_bounds(self):
        if self._controller is None:
            return
        setter = getattr(self._controller, "set_bounds", None)
        if not callable(setter):
            return
        try:
            x, y, width, height = widget_bounds(self._area)
            setter(x, y, width, height, self._area.get_scale_factor())
        except Exception:
            pass

    def _navigate(self, uri):
        self.uri = str(uri or "")
        self._pending_uri = self.uri
        if self._controller is None:
            return
        navigate = getattr(self._controller, "navigate", None)
        if callable(navigate):
            navigate(self._pending_uri)
            self._pending_uri = ""

    def _close_controller(self):
        request = self._controller_request
        self._controller_request = None
        controller = self._controller
        self._controller = None
        if request is not None:
            # The request owns the controller and environment it created.
            # Cancelling it also closes an already attached controller.
            cancel = getattr(request, "cancel", None)
            if callable(cancel):
                try:
                    cancel()
                except Exception:
                    pass
            return
        if controller is None:
            return
        close = getattr(controller, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass

    def show_error(self, message):
        """Show an asynchronous controller error in place of the host."""
        self._show_error(str(message))

    def _show_error(self, message):
        if self._error_label is not None:
            return
        self.remove(self._area)
        label = Gtk.Label(label=message)
        label.set_wrap(True)
        label.set_justify(Gtk.Justification.CENTER)
        label.set_vexpand(True)
        label.set_valign(Gtk.Align.CENTER)
        self.append(label)
        self._error_label = label

    # -- WebKit-shaped UI API --------------------------------------------- #
    def load_uri(self, uri):
        self._navigate(uri)

    def get_uri(self):
        return self.uri

    def get_title(self):
        return self.title

    def get_settings(self):
        return self._settings

    def can_go_back(self):
        getter = getattr(self._controller, "can_go_back", None)
        return bool(getter()) if callable(getter) else False

    def can_go_forward(self):
        getter = getattr(self._controller, "can_go_forward", None)
        return bool(getter()) if callable(getter) else False

    def go_back(self):
        action = getattr(self._controller, "go_back", None)
        if callable(action):
            action()

    def go_forward(self):
        action = getattr(self._controller, "go_forward", None)
        if callable(action):
            action()

    def reload(self):
        action = getattr(self._controller, "reload", None)
        if callable(action):
            action()

    def focus(self):
        action = getattr(self._controller, "focus", None)
        if callable(action):
            action()

    def evaluate_javascript(self, script, *args, **kwargs):
        evaluator = getattr(self._controller, "evaluate_javascript", None)
        if callable(evaluator):
            return evaluator(script, *args, **kwargs)
        from webstudio.browser.compat import UnsupportedFeatureException
        raise UnsupportedFeatureException(
            "WebView2 script evaluation is not available yet.")

    # -- controller callbacks --------------------------------------------- #
    def set_uri(self, uri):
        self.uri = str(uri or "")

    def set_title(self, title):
        self.title = str(title or "")

    def emit_load_event(self, event):
        self.emit("load-changed", int(event))


__all__ = [
    "LoadEvent", "WebView2Host", "WebView2HostError", "surface_handle",
    "widget_bounds", "widget_handle",
]
