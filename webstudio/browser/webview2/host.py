# -*- coding: utf-8 -*-
"""GTK host widget for a WebView2 controller.

GTK4 does not expose ``Gdk.Win32Surface`` through PyGObject on MSYS2, so the
Win32 handle is read from the GDK surface pointer and
``gdk_win32_surface_get_handle``.  The controller itself is injected: the host
owns the widget, HWND, bounds, focus and teardown, while the binding module
owns COM.
"""

import base64
import ctypes
import json
import os
import struct
import sys
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import GLib, GObject, Gtk

from webstudio.browser.webview2 import binding_available
from webstudio.browser.webview2.bridge import WebView2ScriptBridge
from webstudio.browser.webview2.events import LoadEvent
from webstudio.browser.webview2.runtime import find_runtime


class WebView2HostError(RuntimeError):
    """The GTK host or the Win32 surface could not be prepared."""


class _HostSettings:
    def __init__(self):
        self.developer_extras = False

    def set_enable_developer_extras(self, enabled):
        self.developer_extras = bool(enabled)


class _JavascriptResult:
    """The ``JSC.Value``-shaped result WebKit async callbacks finish with."""

    __slots__ = ("_value", "_error")

    def __init__(self, value=None, error=None):
        self._value = value
        self._error = error

    def _raise_error(self):
        if self._error is not None:
            raise self._error

    def to_json(self, *_args):
        self._raise_error()
        value = self._value
        if value is None or isinstance(value, (dict, list)):
            return value
        try:
            return json.dumps(value, ensure_ascii=False)
        except (TypeError, ValueError):
            return json.dumps(str(value))

    def to_string(self):
        self._raise_error()
        return str(self._value)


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
        on_new_window=host.emit_new_window,
        on_process_failed=host.emit_process_failed,
        on_permission_requested=host.emit_permission_requested,
    )


class WebView2Host(Gtk.Box):
    """A GTK widget that owns a WebView2 controller and its Win32 bounds."""

    IS_WEBVIEW2 = True

    __gsignals__ = {
        "load-changed": (
            GObject.SignalFlags.RUN_FIRST, None, (int,)),
        "new-window-requested": (
            GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "process-failed": (
            GObject.SignalFlags.RUN_FIRST, None, (int,)),
        "permission-requested": (
            GObject.SignalFlags.RUN_FIRST, None, (str, int)),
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
        self._cdp = None
        self._loading = False
        self._load_events = 0
        self._last_load_event = None
        self._driver_error = None
        self._ws_driver_prepared = False
        self._ws_driver_error = None
        self._ws_cdp_subscriptions = []
        self._script_bridge = WebView2ScriptBridge(self)
        self._ws_hooks_installed = False

        self._area.set_focusable(True)
        focus_controller = Gtk.EventControllerFocus()
        focus_controller.connect("enter", self._on_focus_enter)
        self._area.add_controller(focus_controller)

        self._area.connect("realize", self._on_realize)
        self._area.connect("unrealize", self._on_unrealize)
        self._area.connect("resize", self._on_resize)
        self._area.connect("notify::scale-factor", self._on_scale_changed)
        # A WebView2 controller is a native child of the toplevel HWND, not a
        # GTK child of this box.  GTK can therefore hide/unmap a background
        # tab without touching the WebView2 HWND, leaving the old page visible
        # above the new tab.  Mirror the GTK mapped state onto the controller.
        self.connect("map", self._on_map)
        self.connect("unmap", self._on_unmap)
        self.connect("notify::root", self._on_root_changed)
        self.connect("destroy", self._on_destroy)

    # -- controller lifecycle --------------------------------------------- #
    def _on_realize(self, _area):
        if (self._controller is not None
                or self._controller_request is not None
                or self._error_label is not None):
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
            if self._error_label is not None:
                # The factory can report a synchronous failure before it
                # returns its request.  Do not retain that failed request or
                # a synchronously returned controller.
                cancel = getattr(controller, "cancel", None)
                if not callable(cancel):
                    cancel = getattr(controller, "close", None)
                if callable(cancel):
                    try:
                        cancel()
                    except Exception:
                        pass
                return
            if hasattr(controller, "set_bounds"):
                self.attach_controller(controller)
            else:
                self._controller_request = controller

    def attach_controller(self, controller):
        """Attach a controller created synchronously or asynchronously."""
        if self._controller is not None or self._error_label is not None:
            close = getattr(controller, "close", None)
            if callable(close):
                close()
            return
        self._controller = controller
        self._install_webview2_hooks()
        self._sync_visibility()
        if self._pending_uri:
            self._navigate(self._pending_uri)
        self._update_bounds()

    def _install_webview2_hooks(self):
        """Install the recorder/eyedropper bridge and page-side helpers.

        Hooks are best-effort: a page that rejects the bridge must not stop the
        browser panel from opening.
        """
        if self._ws_hooks_installed:
            return
        self._ws_hooks_installed = True
        try:
            self._script_bridge.install(self.cdp)
        except Exception as exc:
            print("Could not install WebView2 page hooks: %s" % (exc,))

    def set_script_message_handler(self, name, callback):
        """Register a handler for ``window.webkit.messageHandlers[name]``."""
        self._script_bridge.set_handler(name, callback)

    def _on_binding_called(self, payload):
        return self._script_bridge.on_binding_called(payload)

    @property
    def controller(self):
        """The attached WebView2 controller, or ``None`` before realization."""
        return self._controller

    @property
    def cdp(self):
        """The synchronous CDP client for the attached controller."""
        if self._controller is None:
            raise WebView2HostError(
                "The WebView2 controller is not ready yet.")
        if self._cdp is None:
            from webstudio.browser.webview2.cdp import CDPClient
            self._cdp = CDPClient(self._controller)
        return self._cdp

    def wait_for_controller(self, timeout=15.0):
        """Pump the main loop until the asynchronous controller arrives."""
        if self._controller is not None:
            return self._controller
        deadline = time.monotonic() + max(0.0, float(timeout))
        context = GLib.MainContext.default()
        while self._controller is None:
            if self._error_label is not None:
                raise WebView2HostError(
                    "The WebView2 controller could not be created.")
            if time.monotonic() >= deadline:
                raise WebView2HostError(
                    "Timed out waiting for the WebView2 controller.")
            if context.pending():
                context.iteration(False)
            else:
                time.sleep(0.002)
        return self._controller

    def _begin_load(self):
        self._loading = True
        self._load_events += 1

    def is_loading(self):
        return bool(self._loading)

    def get_load_state(self):
        """A small backend-neutral load snapshot for the automation driver."""
        return {
            "loading": bool(self._loading),
            "events": int(self._load_events),
            "last": self._last_load_event,
            "uri": self.get_uri(),
            "title": self.get_title(),
        }

    def _on_unrealize(self, _area):
        self._close_controller()

    def _on_destroy(self, _widget):
        self._close_controller()

    def _on_resize(self, _widget, _width, _height):
        self._update_bounds()

    def _on_scale_changed(self, _widget, _pspec):
        self._update_bounds()

    def _on_map(self, _widget):
        # Reparenting between the sidebar and the detached window can leave a
        # realized widget without a fresh realize signal.  Recreate the native
        # controller against the new toplevel HWND in that case.
        if (self._controller is None and self._controller_request is None
                and self._error_label is None):
            self._on_realize(self._area)
        self._update_bounds()
        self._sync_visibility()

    def _on_unmap(self, _widget):
        self._sync_visibility()

    def _on_root_changed(self, _widget, _pspec):
        if self.get_root() is None:
            if (self._controller is not None
                    or self._controller_request is not None):
                self._close_controller()
            return
        if self.get_mapped():
            self._on_map(self)

    def _sync_visibility(self):
        """Hide the native controller whenever this GTK tab is not mapped."""
        setter = getattr(self._controller, "set_visible", None)
        if not callable(setter):
            return
        try:
            setter(bool(self.get_mapped() and self.get_visible()))
        except Exception:
            pass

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
            self._begin_load()
            try:
                navigate(self._pending_uri)
            except Exception:
                # A rejected URI must not leave the UI and automation waiting
                # for a load event that will never arrive.
                self._loading = False
                self._pending_uri = ""
                raise
            self._pending_uri = ""

    def _close_controller(self):
        # A reparent/reattach tears down the native controller.  Remember the
        # current document so the replacement controller does not come back
        # blank after the browser panel moves between windows.
        if self._controller is not None and self.get_uri():
            self._pending_uri = self.get_uri()
        # The old controller's load state is meaningless once it is gone.
        self._loading = False
        self._ws_hooks_installed = False
        # The automation subscriptions belong to the old CDP connection.  The
        # driver must prepare the replacement controller again or dialogs,
        # downloads and page events would silently stop working after a
        # sidebar/detached-window move.
        self._ws_driver_prepared = False
        self._ws_driver_error = None
        subscriptions = getattr(self, "_ws_cdp_subscriptions", None) or []
        self._ws_cdp_subscriptions = []
        for subscription in subscriptions:
            try:
                subscription.close()
            except Exception:
                pass
        self._script_bridge.close()
        cdp = self._cdp
        self._cdp = None
        if cdp is not None:
            try:
                cdp.close()
            except Exception:
                pass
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
        # An asynchronous controller can still be pending (or attached) when
        # environment creation fails.  Cancel it before replacing the area so
        # the failed host cannot keep a native WebView2 window alive.
        if self._controller is not None or self._controller_request is not None:
            self._close_controller()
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

    def _start_history_action(self, name):
        action = getattr(self._controller, name, None)
        if not callable(action):
            return
        self._begin_load()
        try:
            action()
        except Exception:
            self._loading = False
            raise

    def go_back(self):
        self._start_history_action("go_back")

    def go_forward(self):
        self._start_history_action("go_forward")

    def reload(self):
        self._start_history_action("reload")

    def focus(self):
        action = getattr(self._controller, "focus", None)
        if callable(action):
            action()

    def evaluate_javascript(self, script, *args, **kwargs):
        """Evaluate a top-frame script through CDP.

        WebKit callers pass ``(length, world, source, cancellable, callback,
        user_data)`` after the script.  When a callback is present, invoke it
        with a result that :meth:`evaluate_javascript_finish` understands so
        UI helpers such as the locator probe work unchanged.  Direct callers
        receive the decoded value synchronously.
        """
        callback = None
        user_data = None
        if len(args) >= 5 and callable(args[4]):
            callback = args[4]
            if len(args) >= 6:
                user_data = args[5]
        elif callable(kwargs.get("callback")):
            callback = kwargs.get("callback")
            user_data = kwargs.get("user_data")

        try:
            value = self._evaluate_javascript_value(script, kwargs)
        except Exception as exc:
            if callback is None:
                raise
            callback(self, _JavascriptResult(error=exc), user_data)
            return None
        result = _JavascriptResult(value)
        if callback is not None:
            callback(self, result, user_data)
            return None
        return value

    def _evaluate_javascript_value(self, script, kwargs):
        if self._controller is None:
            from webstudio.browser.compat import UnsupportedFeatureException
            raise UnsupportedFeatureException(
                "The WebView2 controller is not ready yet.")
        params = {
            "expression": str(script),
            "returnByValue": True,
            "awaitPromise": bool(kwargs.get("await_promise", False)),
        }
        result = self.cdp.call(
            "Runtime.evaluate", params, timeout=kwargs.get("timeout"))
        details = result.get("exceptionDetails")
        if details:
            from webstudio.browser.compat import JavascriptException
            message = details.get("text") or "JavaScript evaluation failed"
            exception = details.get("exception") or {}
            description = exception.get("description")
            if description:
                message = description
            raise JavascriptException(str(message))
        remote = result.get("result") or {}
        return remote.get("value")

    def evaluate_javascript_finish(self, result):
        """The WebKit-shaped finish call for an async evaluation callback."""
        if isinstance(result, _JavascriptResult):
            if result._error is not None:
                raise result._error
            return result
        return result

    def capture_screenshot(self, path, full=False):
        """Capture the viewport or full page to ``path`` through CDP."""
        if self._controller is None:
            from webstudio.browser.compat import UnsupportedFeatureException
            raise UnsupportedFeatureException(
                "The WebView2 controller is not ready yet.")
        params = {"format": "png"}
        if full:
            metrics = self.cdp.call("Page.getLayoutMetrics")
            size = (metrics.get("cssContentSize")
                    or metrics.get("contentSize") or {})
            width = float(size.get("width") or 0)
            height = float(size.get("height") or 0)
            if width <= 0 or height <= 0:
                raise WebView2HostError(
                    "The browser did not report a full-page size.")
            params["clip"] = {
                "x": 0, "y": 0,
                "width": width, "height": height, "scale": 1,
            }
            params["captureBeyondViewport"] = True
        else:
            params["captureBeyondViewport"] = False
        result = self.cdp.call("Page.captureScreenshot", params)
        data = result.get("data") if isinstance(result, dict) else None
        if not data:
            raise WebView2HostError("The browser returned an empty screenshot.")
        try:
            raw = base64.b64decode(data)
        except Exception as exc:
            raise WebView2HostError(
                "The browser returned an unreadable screenshot: %s" % (exc,)
            ) from exc
        target = os.path.abspath(os.path.expanduser(str(path)))
        parent = os.path.dirname(target)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(target, "wb") as handle:
            handle.write(raw)
        width = height = 0
        if len(raw) >= 24 and raw[:8] == b"\x89PNG\r\n\x1a\n":
            width, height = struct.unpack(">II", raw[16:24])
        return {
            "path": target,
            "region": "full" if full else "visible",
            "width": int(width),
            "height": int(height),
        }

    # -- controller callbacks --------------------------------------------- #
    def set_uri(self, uri):
        self.uri = str(uri or "")

    def set_title(self, title):
        self.title = str(title or "")

    def emit_load_event(self, event):
        event = int(event)
        self._last_load_event = event
        self._load_events += 1
        self._loading = event != LoadEvent.FINISHED
        self.emit("load-changed", event)

    def emit_new_window(self, uri):
        self.emit("new-window-requested", str(uri or ""))

    def emit_process_failed(self, kind):
        self.emit("process-failed", int(kind))

    def emit_permission_requested(self, uri, kind):
        self.emit("permission-requested", str(uri or ""), int(kind))


__all__ = [
    "LoadEvent", "WebView2Host", "WebView2HostError", "surface_handle",
    "widget_bounds", "widget_handle",
]
