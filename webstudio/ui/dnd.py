# -*- coding: utf-8 -*-
"""Shared drag-and-drop helpers for the variable and action lists.

Both lists show the same drop feedback: the top and bottom edges of a row
move the dragged item above or below it, while the middle nests it when the
row can hold children.  Keeping the zones and the visual classes here means
the two lists cannot drift apart.  File lists dropped from other applications
use the same helper, so accepting them is not tied to one panel.
"""
import gi

gi.require_version("Gtk", "4.0")

from gi.repository import Gdk, GLib, GObject, Gtk

from webstudio.ui.autoscroll import (
    AUTOSCROLL_INTERVAL_MS as AUTOSCROLL_INTERVAL,
    AUTOSCROLL_MAX_STEP as AUTOSCROLL_MAX,
    EDGE_ZONE as AUTOSCROLL_EDGE_ZONE,
    autoscroll_speed,
    clamped_scroll_value,
)

from webstudio.ui.icons import Icon

DROP_ZONES = ("above", "under", "inside")

# Drag-to-edge scrolling: a narrow band at each edge of the scroller adds
# movement on a timer so a row can be dragged from the top of a long list to
# the bottom without letting go.
EDGE_ZONE = AUTOSCROLL_EDGE_ZONE
AUTOSCROLL_INTERVAL_MS = AUTOSCROLL_INTERVAL
AUTOSCROLL_MAX_STEP = AUTOSCROLL_MAX


def attach_edge_autoscroll(scrolled, drop_widget=None):
    """Scroll ``scrolled`` while a drag hovers near its top or bottom edge.

    Attach this to the outer ``Gtk.ScrolledWindow`` so nested rows share the
    same scroller.  The timer stops on leave, drop, or when the adjustment
    reaches a limit.
    """
    surface = drop_widget or scrolled
    autoscroll = EdgeAutoscroll(scrolled, surface)
    motion = Gtk.DropControllerMotion.new()
    surface.add_controller(motion)
    controller = motion

    motion.connect("motion", lambda _c, _x, y: autoscroll.motion(y))
    motion.connect("enter", lambda _c, _x, y: autoscroll.motion(y))
    motion.connect("leave", lambda _c: autoscroll.leave())
    # Dropping ends the drag; the timer must not keep scrolling afterwards.
    try:
        controller.connect("drag-end", lambda *_a: autoscroll.stop())
    except TypeError:
        pass
    return autoscroll


class EdgeAutoscroll:
    """The timer and clamping behind :func:`attach_edge_autoscroll`."""

    def __init__(self, scrolled, surface=None):
        self.scrolled = scrolled
        self.surface = surface or scrolled
        self.y = None
        self._source = None

    def height(self):
        try:
            return self.surface.get_height()
        except Exception:
            return 0

    def adjustment(self):
        try:
            return self.scrolled.get_vadjustment()
        except Exception:
            return None

    def stop(self):
        if self._source is not None:
            GLib.source_remove(self._source)
            self._source = None

    def leave(self):
        self.y = None
        self.stop()

    def motion(self, y):
        self.y = y
        if autoscroll_speed(y, self.height()):
            self._ensure_timer()
        else:
            self.stop()

    def _ensure_timer(self):
        if self._source is None:
            self._source = GLib.timeout_add(
                AUTOSCROLL_INTERVAL_MS, self.tick)

    def tick(self):
        adj = self.adjustment()
        if adj is None or self.y is None:
            self._source = None
            return GLib.SOURCE_REMOVE
        speed = autoscroll_speed(self.y, self.height())
        if not speed:
            self._source = None
            return GLib.SOURCE_REMOVE
        current = adj.get_value()
        target = clamped_scroll_value(
            current + speed, adj.get_lower(), adj.get_upper(),
            adj.get_page_size())
        adj.set_value(target)
        maximum = max(adj.get_lower(),
                      adj.get_upper() - adj.get_page_size())
        if target == current or target in (adj.get_lower(), maximum):
            self._source = None
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE



def drop_place(can_hold, y, height):
    """Where a pointer at ``y`` falls in a row.

    The outer edges mean "above" and "under" the row.  The middle means
    "inside" when the row can hold children; a row that cannot hold anything
    is split in half so it only has the two move zones.
    """
    if height <= 0:
        return "inside" if can_hold else "above"
    if not can_hold:
        return "above" if y < height / 2 else "under"
    edge = min(max(float(height) * 0.28, 8.0), 24.0)
    if y < edge:
        return "above"
    if y > height - edge:
        return "under"
    return "inside"


def set_drop_zone(row, place):
    """Show the line or highlight that matches the current drop zone."""
    for zone in DROP_ZONES:
        row.remove_css_class(f"drop-{zone}")
    if place in DROP_ZONES:
        row.add_css_class(f"drop-{place}")


def attach_drag_handle(row, prepare, tooltip="Drag to reorder or move",
                       icon=None):
    """Add the standard drag handle to ``row`` and return the button.

    ``prepare`` is called when a drag starts and must return a
    ``Gdk.ContentProvider`` or ``None`` to refuse the drag.  ``icon``, when
    given, returns a paintable used as the drag image (a real card picture).
    """
    handle = Gtk.Button(icon_name=Icon.DRAG_HANDLE)
    handle.add_css_class("flat")
    handle.add_css_class("drag-handle")
    handle.set_valign(Gtk.Align.CENTER)
    handle.set_cursor(Gdk.Cursor.new_from_name("grab"))
    handle.set_tooltip_text(tooltip)

    source = Gtk.DragSource.new()
    source.set_actions(Gdk.DragAction.MOVE)
    source.connect("prepare", lambda _source, _x, _y: prepare())
    def on_drag_begin(_source, drag):
        row.add_css_class("dragging")
        if icon is None:
            return
        try:
            paintable = icon()
        except Exception:
            paintable = None
        if paintable is None:
            return
        width = paintable.get_width()
        height = paintable.get_height()
        source.set_icon(paintable, min(24, width // 2), min(16, height // 2))

    source.connect("drag-begin", on_drag_begin)
    source.connect(
        "drag-end",
        lambda _source, _drag, _delete, r=row: r.remove_css_class("dragging"))
    handle.add_controller(source)
    return handle


def attach_file_drop_target(widget, on_drop):
    """Accept files and folders dragged in from other applications.

    GTK exposes a file drag as a ``Gdk.FileList`` (its ``text/uri-list``
    payload).  Some stacks expose the list as a boxed GType instead of a
    Python class, and a plain URI string is the last fallback.  ``on_drop``
    receives the raw drop value and should return a bool.
    """
    candidates = []
    file_list = getattr(Gdk, "FileList", None)
    if file_list is not None:
        candidates.append(file_list)
        gtype = getattr(file_list, "__gtype__", None)
        if gtype is not None:
            candidates.append(gtype)
    candidates.append(GObject.TYPE_STRING)

    actions = Gdk.DragAction.COPY | Gdk.DragAction.MOVE
    target = None
    for candidate in candidates:
        try:
            target = Gtk.DropTarget.new(candidate, actions)
        except (TypeError, ValueError):
            continue
        break
    if target is None:
        return None

    target.connect(
        "drop", lambda _target, value, _x, _y: bool(on_drop(value)))
    widget.add_controller(target)
    return target


def attach_row_drop_target(row, value_type, can_hold, on_drop,
                           drop_widget=None, y_offset=0):
    """Add the standard above/under/inside drop target to ``row``.

    ``can_hold`` may be a bool or a callable returning one.  ``on_drop`` is
    called as ``on_drop(value, place)`` and should return a bool.

    ``drop_widget`` defaults to ``row``.  Pass the row's parent when the
    parent also covers the row's margins; ``y_offset`` is then the margin
    that sits above the row.
    """
    def can_hold_now():
        return bool(can_hold() if callable(can_hold) else can_hold)

    drop_widget = drop_widget or row
    drop_target = Gtk.DropTarget.new(value_type, Gdk.DragAction.MOVE)

    def offset_now():
        return y_offset() if callable(y_offset) else y_offset

    def place_at(y):
        return drop_place(
            can_hold_now(), y - offset_now(), row.get_height())

    def on_motion(_target, _x, y):
        set_drop_zone(row, place_at(y))
        return Gdk.DragAction.MOVE

    def on_leave(_target, *_args):
        set_drop_zone(row, None)

    def on_drop_value(_target, value, _x, y):
        place = place_at(y)
        set_drop_zone(row, None)
        return on_drop(value, place)

    drop_target.connect("drop", on_drop_value)
    drop_target.connect("motion", on_motion)
    drop_target.connect("leave", on_leave)
    drop_target.connect("enter", on_motion)
    drop_widget.add_controller(drop_target)
    return drop_target
