# -*- coding: utf-8 -*-
"""Small, self-contained helpers for the WebStudio UI motion design.

GTK4 already supports CSS ``transition`` / ``@keyframes`` animations, so most
motion lives in the stylesheet.  These helpers cover the cases CSS cannot:
one-shot class animations that must restart, animated scrolling, and
deferring a ``Gtk.Revealer`` transition so a freshly rebuilt tree does not
re-play every expand animation on every redraw.
"""
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib


def flash(widget, css_class="ws-flash", duration=640):
    """Play a one-shot CSS animation on ``widget`` (restarts if already set)."""
    if widget is None:
        return

    try:
        widget.remove_css_class(css_class)
        widget.add_css_class(css_class)
    except Exception:
        return

    def _cleanup():
        try:
            widget.remove_css_class(css_class)
        except Exception:
            pass
        return False

    GLib.timeout_add(duration, _cleanup)


def smooth_scroll_to(scrolled, target_value, duration=280):
    """Animate the vertical adjustment of ``scrolled`` towards ``target_value``."""
    if scrolled is None:
        return None
    adj = scrolled.get_vadjustment()
    if adj is None:
        return None

    lower = adj.get_lower()
    upper = max(lower, adj.get_upper() - adj.get_page_size())
    target_value = max(lower, min(target_value, upper))
    start = adj.get_value()
    if abs(target_value - start) < 0.5:
        return None

    try:
        target = Adw.PropertyAnimationTarget.new(adj, "value")
        anim = Adw.TimedAnimation.new(scrolled, start, target_value, duration, target)
        anim.set_easing(Adw.Easing.EASE_IN_OUT_CUBIC)
        anim.play()
        return anim
    except Exception:
        try:
            adj.set_value(target_value)
        except Exception:
            pass
        return None


def scroll_child_into_view(scrolled, child, duration=280, margin=28):
    """Centre ``child`` inside ``scrolled`` (or at least bring it into view)."""
    if scrolled is None or child is None:
        return None
    try:
        if not child.get_mapped():
            return None
    except Exception:
        return None

    content = scrolled.get_child()
    if content is None or content is child:
        return None

    try:
        ok, rect = child.compute_bounds(content)
    except Exception:
        return None
    if not ok:
        return None

    adj = scrolled.get_vadjustment()
    page = adj.get_page_size()
    y = rect.origin.y
    height = rect.size.height
    if height >= page:
        return smooth_scroll_to(scrolled, y - margin, duration)
    return smooth_scroll_to(scrolled, y - (page - height) / 2.0, duration)


def enable_revealer_animation(revealer, duration=220):
    """Give ``revealer`` its transition duration once the current frame settles.

    A rebuild creates every revealer with the correct state, so the first
    transition must not be animated.  After the frame we restore the duration,
    which makes later user-driven toggles animate smoothly.
    """
    if revealer is None:
        return
    revealer.set_transition_duration(0)

    def _enable():
        try:
            revealer.set_transition_duration(duration)
        except Exception:
            pass
        return False

    GLib.idle_add(_enable)
