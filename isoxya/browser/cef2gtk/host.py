# -*- coding: utf-8 -*-
"""GTK widget for a CEF off-screen browser.

The browser pixels live in a native BGRA buffer owned by the cef2gtk runtime.
This widget paints that buffer into a normal GTK4 ``DrawingArea``.  There is
no child native window, so clipping, stacking, overview scaling and window
moves are handled entirely by GTK.
"""

import base64
import json
import os
import struct
import time

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gdk, GLib, GObject, Gtk

from isoxya.browser.cef2gtk import native
from isoxya.browser.cef2gtk.cdp import CDPClient
from isoxya.browser.cdp.bridge import CdpScriptBridge
from isoxya.browser.cdp.events import LoadEvent


class Cef2GtkHostError(RuntimeError):
    """The native CEF host or its runtime could not be prepared."""


class _HostSettings:
    def __init__(self):
        self.developer_extras = False

    def set_enable_developer_extras(self, enabled):
        self.developer_extras = bool(enabled)


class _JavascriptResult:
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


def _keyval_to_windows_key(keyval):
    special = {
        Gdk.KEY_BackSpace: 8,
        Gdk.KEY_Tab: 9,
        Gdk.KEY_Return: 13,
        Gdk.KEY_KP_Enter: 13,
        Gdk.KEY_Escape: 27,
        Gdk.KEY_space: 32,
        Gdk.KEY_Page_Up: 33,
        Gdk.KEY_Page_Down: 34,
        Gdk.KEY_End: 35,
        Gdk.KEY_Home: 36,
        Gdk.KEY_Left: 37,
        Gdk.KEY_Up: 38,
        Gdk.KEY_Right: 39,
        Gdk.KEY_Down: 40,
        Gdk.KEY_Insert: 45,
        Gdk.KEY_Delete: 46,
        Gdk.KEY_Shift_L: 16,
        Gdk.KEY_Shift_R: 16,
        Gdk.KEY_Control_L: 17,
        Gdk.KEY_Control_R: 17,
        Gdk.KEY_Alt_L: 18,
        Gdk.KEY_Alt_R: 18,
        Gdk.KEY_Caps_Lock: 20,
        Gdk.KEY_Pause: 19,
        Gdk.KEY_Print: 44,
        Gdk.KEY_Super_L: 91,
        Gdk.KEY_Super_R: 92,
        Gdk.KEY_Menu: 93,
    }
    if keyval in special:
        return special[keyval]
    if Gdk.KEY_F1 <= keyval <= Gdk.KEY_F12:
        return 112 + (keyval - Gdk.KEY_F1)
    unicode_value = Gdk.keyval_to_unicode(keyval)
    if unicode_value:
        char = chr(unicode_value)
        upper = char.upper()
        if len(upper) == 1 and "A" <= upper <= "Z":
            return ord(upper)
        if "0" <= char <= "9":
            return ord(char)
        punctuation = {
            ";": 186, "=": 187, ",": 188, "-": 189, ".": 190, "/": 191,
            "`": 192, "[": 219, "\\": 220, "]": 221, "'": 222,
        }
        if char in punctuation:
            return punctuation[char]
        return unicode_value
    return keyval & 0xFFFF


def _modifier_flags(state):
    flags = 0
    if state & Gdk.ModifierType.SHIFT_MASK:
        flags |= 1 << 1
    if state & Gdk.ModifierType.CONTROL_MASK:
        flags |= 1 << 2
    if state & Gdk.ModifierType.ALT_MASK:
        flags |= 1 << 3
    if state & (Gdk.ModifierType.SUPER_MASK | Gdk.ModifierType.META_MASK):
        flags |= 1 << 7
    return flags


class Cef2GtkHost(Gtk.Box):
    """A normal GTK widget whose contents are painted by CEF OSR."""

    IS_CEF2GTK = True
    # Several UI/automation checks use this flag: CEF exposes CDP for browser
    # control but never creates a child native window.
    IS_CDP = True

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
        del controller_factory  # kept for API compatibility
        self._area = Gtk.DrawingArea()
        self._area.set_hexpand(True)
        self._area.set_vexpand(True)
        self._area.set_focusable(True)
        self._area.set_draw_func(self._draw)
        self.append(self._area)

        self._native = None
        self._native_host = None
        self._callbacks = None
        self._cdp = None
        self._devtools_backlog = []
        self._pending_events = []
        self._event_idle = None
        self._pending_load_events = []
        self._load_idle = None
        self._profile_name = str(profile_name or "Default")
        self._settings = _HostSettings()
        self._pending_uri = ""
        self._created = False
        self._closed_native = False
        self._destroyed = False
        self._error_label = None
        self._inspector = None
        self._loading = False
        self._load_finished = False
        self._load_events = 0
        self._last_load_event = None
        self._ws_driver_prepared = False
        self._ws_driver_error = None
        self._ws_cdp_subscriptions = []
        self._script_bridge = CdpScriptBridge(self)
        self._ws_hooks_installed = False
        self._attach_idle = None
        self._active = True
        self._obscured = False
        self._last_size = (0, 0)
        self._widget_size = (0, 0)
        self._fixed_viewport = None
        self._last_mouse = (0, 0)
        self._pressed_button = 0

        focus = Gtk.EventControllerFocus()
        focus.connect("enter", self._on_focus_enter)
        focus.connect("leave", self._on_focus_leave)
        self._area.add_controller(focus)

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_motion)
        motion.connect("leave", self._on_leave)
        self._area.add_controller(motion)

        click = Gtk.GestureClick()
        click.set_button(0)
        click.connect("pressed", self._on_pressed)
        click.connect("released", self._on_released)
        self._area.add_controller(click)

        scroll = Gtk.EventControllerScroll()
        scroll.set_flags(
            Gtk.EventControllerScrollFlags.VERTICAL
            | Gtk.EventControllerScrollFlags.HORIZONTAL
        )
        scroll.connect("scroll", self._on_scroll)
        self._area.add_controller(scroll)

        key = Gtk.EventControllerKey()
        key.connect("key-pressed", self._on_key_pressed)
        key.connect("key-released", self._on_key_released)
        self._area.add_controller(key)

        self.connect("destroy", self._on_destroy)
        self._attach_idle = GLib.idle_add(self._ensure_browser)

    # -- native lifecycle -------------------------------------------------- #
    def _ensure_native(self):
        if self._native is not None:
            return True
        try:
            runtime = native.runtime()
            runtime.ensure_initialized()
            runtime.ensure_pump()
        except Exception as exc:
            self.show_error(str(exc))
            return False
        self._native = runtime
        return True

    def _ensure_browser(self):
        self._attach_idle = None
        if self._destroyed or self._native_host is not None:
            return False
        if not self._ensure_native():
            return False
        initial = self._pending_uri or self.get_uri() or "about:blank"
        callbacks = native.CefCallbacks()
        # Keep every ctypes callback object alive for the native host's life.
        callbacks.on_frame = native._ON_FRAME(self._on_frame)
        callbacks.on_uri_changed = native._ON_STRING(self._on_uri)
        callbacks.on_title_changed = native._ON_STRING(self._on_title)
        callbacks.on_load_changed = native._ON_LOAD(self._on_load)
        callbacks.on_load_error = native._ON_LOAD_ERROR(self._on_load_error)
        callbacks.on_new_window = native._ON_STRING(self._on_new_window)
        callbacks.on_process_failed = native._ON_LOAD(self._on_process_failed)
        callbacks.on_devtools_message = native._ON_DEVTOOLS(
            self._on_devtools_message)
        callbacks.on_created = native._ON_CREATED(self._on_created)
        callbacks.on_closed = native._ON_CLOSED(self._on_closed)
        self._callbacks = callbacks
        try:
            pointer = self._native.library.cef2gtk_host_create(
                self._profile_name.encode("utf-8"),
                str(initial).encode("utf-8"),
                ctypes_byref(callbacks),
                None,
            )
        except Exception as exc:
            self.show_error("Could not create the CEF browser: %s" % (exc,))
            return False
        if not pointer:
            error = self._native.library.cef2gtk_last_error()
            text = error.decode("utf-8", "replace") if error else ""
            self.show_error(text or "Could not create the CEF browser.")
            return False
        self._native_host = pointer
        self._pending_uri = ""
        width, height = self._area.get_width(), self._area.get_height()
        if width > 0 and height > 0:
            self._resize(width, height)
        self._apply_visibility()
        if self._created:
            self._schedule_attach()
        return False

    def _send_devtools(self, message):
        if self._native is None or self._native_host is None:
            return False
        return bool(self._native.library.cef2gtk_host_send_devtools(
            self._native_host, message, len(message)))

    def _schedule_attach(self):
        if self._attach_idle is None and self._created and not self._destroyed:
            self._attach_idle = GLib.idle_add(self._finish_attach)

    def _finish_attach(self):
        self._attach_idle = None
        if self._destroyed or not self._created or self._native_host is None:
            return False
        self._install_hooks()
        self._apply_visibility()
        if self._pending_uri:
            uri = self._pending_uri
            self._pending_uri = ""
            self._navigate(uri)
        width, height = self._area.get_width(), self._area.get_height()
        if width > 0 and height > 0:
            self._resize(width, height)
        return False

    def _install_hooks(self):
        if self._ws_hooks_installed:
            return
        self._ws_hooks_installed = True
        try:
            self._script_bridge.install(self.cdp)
        except Exception as exc:
            print("Could not install CEF page hooks: %s" % (exc,))

    def _on_destroy(self, _widget):
        self._destroyed = True
        for source in (self._event_idle, self._load_idle):
            if source is not None:
                try:
                    GLib.source_remove(source)
                except Exception:
                    pass
        self._event_idle = None
        self._load_idle = None
        self._pending_events = []
        self._pending_load_events = []
        self._script_bridge.close()
        if self._cdp is not None:
            try:
                self._cdp.close()
            except Exception:
                pass
            self._cdp = None
        if self._native is not None and self._native_host is not None:
            try:
                self._native.library.cef2gtk_host_destroy(self._native_host)
            except Exception:
                pass
            # CEF closes browsers asynchronously.  Pump its loop for a short
            # while so OnBeforeClose runs before the process-wide CEF shutdown
            # at interpreter exit.  Shutting CEF down with a live browser logs
            # a fatal frame-disconnect error.
            deadline = time.monotonic() + 2.0
            while not self._closed_native and time.monotonic() < deadline:
                try:
                    self._native.pump()
                except Exception:
                    break
                time.sleep(0.002)
        self._native_host = None
        self._created = False

    def _on_created(self, _userdata):
        self._created = True
        self._schedule_attach()

    def _on_closed(self, _userdata):
        self._closed_native = True
        self._created = False

    # -- property/callback plumbing --------------------------------------- #
    @property
    def controller(self):
        return self if self._created else None

    @property
    def cdp(self):
        if self._cdp is None:
            if not self._created:
                raise Cef2GtkHostError("The CEF browser is not ready yet.")
            self._cdp = CDPClient(self)
            backlog, self._devtools_backlog = self._devtools_backlog, []
            for message in backlog:
                self._cdp._on_message(message)
        return self._cdp

    def wait_for_controller(self, timeout=20.0):
        if self._created:
            return self
        deadline = time.monotonic() + max(0.0, float(timeout))
        context = GLib.MainContext.default()
        while not self._created:
            if self._destroyed:
                raise Cef2GtkHostError("The CEF browser was destroyed.")
            if self._error_label is not None:
                raise Cef2GtkHostError(
                    "The CEF browser could not be created.")
            if time.monotonic() >= deadline:
                raise Cef2GtkHostError(
                    "Timed out waiting for the CEF browser.")
            if context.pending():
                context.iteration(False)
            else:
                time.sleep(0.002)
        return self

    def _on_frame(self, _userdata):
        if not self._destroyed:
            try:
                self._area.queue_draw()
            except Exception:
                pass

    def _on_uri(self, _userdata, value):
        if value:
            self.set_uri(value.decode("utf-8", "replace"))

    def _on_title(self, _userdata, value):
        if value:
            self.set_title(value.decode("utf-8", "replace"))

    def _queue_load_event(self, event):
        # CEF calls these handlers from inside cef_do_message_loop_work().  Run
        # the GTK signal on an idle callback: handlers such as the recorder
        # re-arm page capture with a synchronous CDP evaluate, and re-entering
        # CEF's message loop from its own callback deadlocks the DevTools
        # response.
        self._pending_load_events.append(int(event))
        if self._load_idle is None and not self._destroyed:
            self._load_idle = GLib.idle_add(self._dispatch_load_events)

    def _on_load(self, _userdata, event):
        self._queue_load_event(event)

    def _dispatch_load_events(self):
        self._load_idle = None
        if self._destroyed:
            self._pending_load_events = []
            return False
        events, self._pending_load_events = self._pending_load_events, []
        for event in events:
            if self._destroyed:
                break
            self.emit_load_event(event)
        return False

    def _on_load_error(self, _userdata, _code, text, url):
        message = text.decode("utf-8", "replace") if text else "Load failed"
        target = url.decode("utf-8", "replace") if url else self.get_uri()
        print("CEF load error for %s: %s" % (target, message))
        self._queue_load_event(LoadEvent.FINISHED)

    def _on_new_window(self, _userdata, value):
        if value:
            self.emit_new_window(value.decode("utf-8", "replace"))

    def _on_process_failed(self, _userdata, kind):
        self.emit_process_failed(int(kind))

    def _on_devtools_message(self, _userdata, data, size):
        try:
            message = ctypes_string(data, size)
        except Exception:
            return
        if self._cdp is None:
            self._devtools_backlog.append(message)
            return
        # Command replies only wake a synchronous waiter, but events invoke
        # application callbacks.  Dispatch events from an idle source so those
        # callbacks can safely issue a new CDP command instead of re-entering
        # CEF's message loop inside this callback.
        try:
            decoded = json.loads(message)
        except (TypeError, ValueError):
            decoded = None
        if isinstance(decoded, dict) and not isinstance(decoded.get("id"), int):
            self._pending_events.append(message)
            if self._event_idle is None and not self._destroyed:
                self._event_idle = GLib.idle_add(self._dispatch_events)
            return
        try:
            self._cdp._on_message(message)
        except Exception as exc:
            print("CEF DevTools message failed: %s" % (exc,))

    def _dispatch_events(self):
        self._event_idle = None
        if self._destroyed:
            self._pending_events = []
            return False
        messages, self._pending_events = self._pending_events, []
        for message in messages:
            if self._destroyed or self._cdp is None:
                break
            try:
                self._cdp._on_message(message)
            except Exception as exc:
                print("CEF DevTools message failed: %s" % (exc,))
        return False

    # -- sizing, visibility and focus ------------------------------------- #
    def set_fixed_viewport(self, width=None, height=None):
        """Render a fixed logical viewport while scaling it into the widget.

        The browser panel can then letterbox a 1024x720 page on any panel
        shape.  Passing ``None`` restores the widget-sized viewport.
        """
        if width is None or height is None or width <= 0 or height <= 0:
            fixed_viewport = None
        else:
            fixed_viewport = (int(width), int(height))
        if fixed_viewport == self._fixed_viewport:
            return
        self._fixed_viewport = fixed_viewport
        self._last_size = (0, 0)
        width, height = self._widget_size
        if width > 0 and height > 0:
            self._resize(width, height)

    def _view_size(self, width, height):
        if self._fixed_viewport is not None:
            return self._fixed_viewport
        return int(width), int(height)

    def _resize(self, width, height):
        width = int(width)
        height = int(height)
        if width <= 0 or height <= 0:
            return
        self._widget_size = (width, height)
        width, height = self._view_size(width, height)
        if (width, height) == self._last_size:
            return
        self._last_size = (width, height)
        if self._native is not None and self._native_host is not None:
            self._native.library.cef2gtk_host_set_view(
                self._native_host, width, height)

    def _map_event_point(self, x, y):
        """Map widget coordinates into the fixed logical viewport."""
        width, height = self._widget_size
        if self._fixed_viewport is None or width <= 0 or height <= 0:
            return int(x), int(y)
        view_width, view_height = self._fixed_viewport
        return (int(round(float(x) * view_width / width)),
                int(round(float(y) * view_height / height)))

    def _event_scale(self):
        width, height = self._widget_size
        if self._fixed_viewport is None or width <= 0 or height <= 0:
            return 1.0, 1.0
        view_width, view_height = self._fixed_viewport
        return (view_width / float(width), view_height / float(height))

    def _apply_visibility(self):
        if self._native is None or self._native_host is None:
            return
        visible = bool(self._active and not self._obscured)
        self._native.library.cef2gtk_host_set_visible(
            self._native_host, 1 if visible else 0)

    def set_active(self, active):
        self._active = bool(active)
        self._apply_visibility()

    def set_obscured(self, obscured):
        self._obscured = bool(obscured)
        self._apply_visibility()

    def _on_focus_enter(self, _controller):
        if not self._load_finished:
            return
        self.focus()

    def _on_focus_leave(self, _controller):
        if self._native is not None and self._native_host is not None:
            try:
                self._native.library.cef2gtk_host_set_focus(
                    self._native_host, 0)
            except Exception:
                pass

    def focus(self):
        if self._native is not None and self._native_host is not None:
            self._native.library.cef2gtk_host_set_focus(
                self._native_host, 1)

    # -- painting ----------------------------------------------------------
    def _draw(self, area, cr, width, height):
        self._resize(width, height)
        if self._native is None or self._native_host is None:
            cr.set_source_rgb(1.0, 1.0, 1.0)
            cr.paint()
            return
        pointer = ctypes_void_p()
        frame_width = ctypes_int()
        frame_height = ctypes_int()
        stride = ctypes_int()
        got = self._native.library.cef2gtk_host_get_frame(
            self._native_host, ctypes_byref(pointer),
            ctypes_byref(frame_width), ctypes_byref(frame_height),
            ctypes_byref(stride))
        if not got or not pointer.value or frame_width.value <= 0:
            cr.set_source_rgb(1.0, 1.0, 1.0)
            cr.paint()
            return
        try:
            buffer = ctypes_cast(
                pointer, max(0, stride.value * frame_height.value))
            surface = cairo.ImageSurface.create_for_data(
                buffer, cairo.FORMAT_ARGB32, frame_width.value,
                frame_height.value, stride.value)
            cr.save()
            cr.rectangle(0, 0, width, height)
            cr.clip()
            cr.scale(width / float(frame_width.value),
                     height / float(frame_height.value))
            cr.set_source_surface(surface, 0, 0)
            cr.paint()
            cr.restore()
        finally:
            self._native.library.cef2gtk_host_unlock_frame(
                self._native_host)

    # -- input -------------------------------------------------------------
    def _event_modifiers(self, controller=None):
        try:
            state = controller.get_current_event_state() if controller else 0
        except Exception:
            state = 0
        return _modifier_flags(state or 0)

    def _on_motion(self, controller, x, y):
        self._last_mouse = self._map_event_point(x, y)
        if self._native is None or self._native_host is None:
            return
        self._native.library.cef2gtk_host_mouse_move(
            self._native_host, self._last_mouse[0], self._last_mouse[1],
            self._event_modifiers(controller), 0)

    def _on_leave(self, _controller):
        if self._native is None or self._native_host is None:
            return
        self._native.library.cef2gtk_host_mouse_move(
            self._native_host, self._last_mouse[0], self._last_mouse[1],
            0, 1)

    def _on_pressed(self, gesture, n_press, x, y):
        self._area.grab_focus()
        if self._native is None or self._native_host is None:
            return
        button = gesture.get_current_button() or 1
        self._pressed_button = int(button)
        x, y = self._map_event_point(x, y)
        self._native.library.cef2gtk_host_mouse_click(
            self._native_host, int(x), int(y),
            self._event_modifiers(gesture), int(button), 0, int(n_press))

    def _on_released(self, gesture, n_press, x, y):
        if self._native is None or self._native_host is None:
            return
        button = self._pressed_button or gesture.get_current_button() or 1
        x, y = self._map_event_point(x, y)
        self._native.library.cef2gtk_host_mouse_click(
            self._native_host, int(x), int(y),
            self._event_modifiers(gesture), int(button), 1, int(n_press))
        self._pressed_button = 0

    def _on_scroll(self, controller, dx, dy):
        if self._native is None or self._native_host is None:
            return False
        try:
            scale_x, scale_y = self._event_scale()
        except (TypeError, ValueError, AttributeError):
            scale_x = scale_y = 1.0
        delta_x = int(round(float(dx) * 120.0 * scale_x))
        # GTK reports positive Y as downward; CEF's wheel delta follows the
        # Windows convention where positive Y is upward.
        delta_y = -int(round(float(dy) * 120.0 * scale_y))
        if delta_x or delta_y:
            self._native.library.cef2gtk_host_mouse_wheel(
                self._native_host, self._last_mouse[0],
                self._last_mouse[1], self._event_modifiers(controller),
                delta_x, delta_y)
        return True

    def _on_key_pressed(self, controller, keyval, keycode, state):
        if self._native is None or self._native_host is None:
            return False
        modifiers = _modifier_flags(state)
        windows_key = _keyval_to_windows_key(keyval)
        self._native.library.cef2gtk_host_key_event(
            self._native_host, 0, modifiers, windows_key, int(keycode), 0, 0)
        unicode_value = Gdk.keyval_to_unicode(keyval)
        if unicode_value and not (modifiers & ((1 << 2) | (1 << 3) | (1 << 7))):
            self._native.library.cef2gtk_host_key_event(
                self._native_host, 2, modifiers, windows_key,
                int(keycode), int(unicode_value), 0)
        return True

    def _on_key_released(self, controller, keyval, keycode, state):
        if self._native is None or self._native_host is None:
            return False
        self._native.library.cef2gtk_host_key_event(
            self._native_host, 3, _modifier_flags(state),
            _keyval_to_windows_key(keyval), int(keycode), 0, 0)
        return True

    # -- WebKit-shaped UI API --------------------------------------------- #
    def load_uri(self, uri):
        self._navigate(uri)

    def get_uri(self):
        return self.uri

    def get_title(self):
        return self.title

    def get_settings(self):
        return self._settings

    def _begin_load(self):
        self._loading = True
        self._load_finished = False
        self._load_events += 1

    def is_loading(self):
        return bool(self._loading)

    def get_load_state(self):
        return {
            "loading": bool(self._loading),
            "events": int(self._load_events),
            "last": self._last_load_event,
            "uri": self.get_uri(),
            "title": self.get_title(),
        }

    def _navigate(self, uri):
        self.uri = str(uri or "")
        if self._native is None or self._native_host is None:
            self._pending_uri = self.uri
            return
        self._begin_load()
        try:
            self._native.library.cef2gtk_host_navigate(
                self._native_host, self.uri.encode("utf-8"))
        except Exception:
            self._loading = False
            raise
        self._pending_uri = ""

    def can_go_back(self):
        if self._native is None or self._native_host is None:
            return False
        return bool(self._native.library.cef2gtk_host_can_go_back(
            self._native_host))

    def can_go_forward(self):
        if self._native is None or self._native_host is None:
            return False
        return bool(self._native.library.cef2gtk_host_can_go_forward(
            self._native_host))

    def _history_action(self, name, *args):
        if self._native is None or self._native_host is None:
            return
        self._begin_load()
        try:
            getattr(self._native.library, name)(
                self._native_host, *args)
        except Exception:
            self._loading = False
            raise

    def go_back(self):
        self._history_action("cef2gtk_host_go_back")

    def go_forward(self):
        self._history_action("cef2gtk_host_go_forward")

    def reload(self):
        self._history_action("cef2gtk_host_reload", 0)

    def stop(self):
        if self._native is not None and self._native_host is not None:
            self._native.library.cef2gtk_host_stop(self._native_host)

    def get_inspector(self):
        # CEF OSR does not provide a dockable GTK inspector.  Returning None
        # makes the existing toolbar disable its DevTools button cleanly.
        return None

    def set_script_message_handler(self, name, callback):
        self._script_bridge.set_handler(name, callback)

    def evaluate_javascript(self, script, *args, **kwargs):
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
        if not self._created:
            from isoxya.browser.compat import UnsupportedFeatureException
            raise UnsupportedFeatureException(
                "The CEF browser is not ready yet.")
        params = {
            "expression": str(script),
            "returnByValue": True,
            "awaitPromise": bool(kwargs.get("await_promise", False)),
        }
        result = self.cdp.call(
            "Runtime.evaluate", params, timeout=kwargs.get("timeout"))
        details = result.get("exceptionDetails")
        if details:
            from isoxya.browser.compat import JavascriptException
            message = details.get("text") or "JavaScript evaluation failed"
            exception = details.get("exception") or {}
            description = exception.get("description")
            if description:
                message = description
            raise JavascriptException(str(message))
        remote = result.get("result") or {}
        return remote.get("value")

    def evaluate_javascript_finish(self, result):
        if isinstance(result, _JavascriptResult):
            if result._error is not None:
                raise result._error
            return result
        return result

    def capture_screenshot(self, path, full=False):
        if not self._created:
            from isoxya.browser.compat import UnsupportedFeatureException
            raise UnsupportedFeatureException(
                "The CEF browser is not ready yet.")
        params = {"format": "png"}
        if full:
            metrics = self.cdp.call("Page.getLayoutMetrics")
            size = (metrics.get("cssContentSize")
                    or metrics.get("contentSize") or {})
            width = float(size.get("width") or 0)
            height = float(size.get("height") or 0)
            if width <= 0 or height <= 0:
                raise Cef2GtkHostError(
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
            raise Cef2GtkHostError("The browser returned an empty screenshot.")
        try:
            raw = base64.b64decode(data)
        except Exception as exc:
            raise Cef2GtkHostError(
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

    # -- callback helpers --------------------------------------------------
    def set_uri(self, uri):
        self.uri = str(uri or "")

    def set_title(self, title):
        self.title = str(title or "")

    def emit_load_event(self, event):
        event = int(event)
        self._last_load_event = event
        self._load_events += 1
        self._loading = event != LoadEvent.FINISHED
        self._load_finished = event == LoadEvent.FINISHED
        self.emit("load-changed", event)

    def emit_new_window(self, uri):
        self.emit("new-window-requested", str(uri or ""))

    def emit_process_failed(self, kind):
        self.emit("process-failed", int(kind))

    def emit_permission_requested(self, uri, kind):
        self.emit("permission-requested", str(uri or ""), int(kind))

    def show_error(self, message):
        if self._error_label is not None:
            return
        if self._native is not None and self._native_host is not None:
            try:
                self._native.library.cef2gtk_host_destroy(self._native_host)
            except Exception:
                pass
            self._native_host = None
        self.remove(self._area)
        label = Gtk.Label(label=str(message))
        label.set_wrap(True)
        label.set_justify(Gtk.Justification.CENTER)
        label.set_vexpand(True)
        label.set_valign(Gtk.Align.CENTER)
        self.append(label)
        self._error_label = label


# Small wrappers keep the ctypes names out of the hot painting path and make
# the import surface obvious to readers.
import ctypes as _ctypes


def ctypes_byref(value):
    return _ctypes.byref(value)


def ctypes_void_p():
    return _ctypes.c_void_p()


def ctypes_int():
    return _ctypes.c_int()


def ctypes_cast(pointer, size):
    address = pointer.value if isinstance(pointer, _ctypes.c_void_p) else int(pointer)
    return (_ctypes.c_ubyte * max(0, int(size))).from_address(address)


def ctypes_string(pointer, size):
    return _ctypes.string_at(pointer, size)


__all__ = ["Cef2GtkHost", "Cef2GtkHostError"]
