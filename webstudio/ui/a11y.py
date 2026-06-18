# -*- coding: utf-8 -*-
"""Accessible names for the icon-only controls.

An icon carries no text, so a screen reader announces nothing for the button
that holds it.  Every icon-only control in WebStudio already has a tooltip
that says what it does; this module copies that text into the accessible
name, which is what assistive technology actually reads out.

Call :func:`describe_icon_controls` on a window once it is built, and on any
list row that is built after the window was shown.  It is safe to call more
than once: the tooltip is re-read each time, and a control is wired to keep
its name in sync only once.
"""
import weakref

from gi.repository import Gtk

# Controls whose tooltip already updates their accessible name.  A weak set
# so a rebuilt row does not keep its old buttons alive.
_WATCHED = weakref.WeakSet()


def _label_for(widget):
    """The name a screen reader should read for ``widget``, or ``None``."""
    tooltip = (widget.get_tooltip_text() or "").strip()
    if tooltip:
        return tooltip
    # No tooltip: fall back to the icon name, which is at least descriptive
    # ("edit-copy-symbolic" -> "Edit copy") instead of silent.
    icon_name = None
    try:
        icon_name = widget.get_icon_name()
    except AttributeError:
        return None
    words = str(icon_name or "")
    if words.endswith("-symbolic"):
        words = words[: -len("-symbolic")]
    words = words.replace("-", " ").replace("_", " ").strip()
    return words.capitalize() or None


def _has_visible_text(widget):
    """Whether the control already shows text, so it needs no extra name."""
    try:
        return bool((widget.get_label() or "").strip())
    except AttributeError:
        return False


def _is_icon_only(widget):
    if _has_visible_text(widget):
        return False
    if isinstance(widget, (Gtk.Button, Gtk.MenuButton)):
        return True
    return False


def _apply(widget):
    label = _label_for(widget)
    if not label:
        return
    # A missing accessibility name must never break the window: GTK built
    # without the accessible interface, or a much older runtime that lacks
    # Gtk.AccessibleProperty, simply keeps the tooltip it already had.
    try:
        widget.update_property([Gtk.AccessibleProperty.LABEL], [label])
    except (AttributeError, TypeError):
        pass


def _on_tooltip_changed(widget, _pspec):
    _apply(widget)


def _walk(root):
    stack = [root]
    while stack:
        widget = stack.pop()
        yield widget
        child = widget.get_first_child()
        while child is not None:
            stack.append(child)
            child = child.get_next_sibling()


def describe_icon_controls(root):
    """Give every icon-only control below ``root`` its accessible name."""
    if root is None:
        return
    for widget in _walk(root):
        if not _is_icon_only(widget):
            continue
        _apply(widget)
        if widget not in _WATCHED:
            _WATCHED.add(widget)
            widget.connect("notify::tooltip-text", _on_tooltip_changed)
