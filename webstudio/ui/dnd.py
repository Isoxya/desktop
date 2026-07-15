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

from gi.repository import Gdk, GObject, Gtk

DROP_ZONES = ("above", "under", "inside")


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


def attach_drag_handle(row, prepare, tooltip="Drag to reorder or move"):
    """Add the standard drag handle to ``row`` and return the button.

    ``prepare`` is called when a drag starts and must return a
    ``Gdk.ContentProvider`` or ``None`` to refuse the drag.
    """
    handle = Gtk.Button(icon_name="list-drag-handle-symbolic")
    handle.add_css_class("flat")
    handle.add_css_class("drag-handle")
    handle.set_valign(Gtk.Align.CENTER)
    handle.set_cursor(Gdk.Cursor.new_from_name("grab"))
    handle.set_tooltip_text(tooltip)

    source = Gtk.DragSource.new()
    source.set_actions(Gdk.DragAction.MOVE)
    source.connect("prepare", lambda _source, _x, _y: prepare())
    source.connect(
        "drag-begin", lambda _source, _drag, r=row: r.add_css_class("dragging"))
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

    def place_at(y):
        return drop_place(can_hold_now(), y - y_offset, row.get_height())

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
