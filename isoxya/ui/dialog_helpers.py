# -*- coding: utf-8 -*-
"""Shared helpers for the small GTK dialogs and settings pages."""


import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, GLib

from isoxya.app.helpers import start_daemon_thread
from isoxya.ui import file_dialogs


def _plain_row(title="", subtitle=""):
    row = Adw.ActionRow(title=title, subtitle=subtitle)
    row.set_use_markup(False)
    return row

def _scroll_boxed_list(list_box, inset=6):
    """Return a scroller that shows a ``boxed-list`` without clipping it.

    A ``boxed-list`` paints a shadow just outside its bounds, so it needs a
    small inset.  The inset must live on a holder *inside* the scroller: any
    padding on the scroller itself is part of the scrollable area and gets
    cropped, which is what made the list look cut off on three sides.
    """
    holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    holder.set_margin_top(inset)
    holder.set_margin_bottom(inset)
    holder.set_margin_start(inset)
    holder.set_margin_end(inset)
    holder.append(list_box)

    scrolled = Gtk.ScrolledWindow()
    scrolled.set_vexpand(True)
    scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scrolled.set_child(holder)
    return scrolled

def _call_on_saved(handler, config, new_name):
    """Invoke a settings save callback, tolerating the older zero-arg form.

    The dialog gained a ``(config, new_name)`` signature so app and project
    settings can be stored differently; callbacks that still take no arguments
    keep working.
    """
    import inspect

    try:
        params = inspect.signature(handler).parameters
    except (TypeError, ValueError):
        return handler(config, new_name)

    required = [p for p in params.values()
                if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
                and p.default is p.empty]
    has_varargs = any(p.kind == p.VAR_POSITIONAL for p in params.values())
    if has_varargs or len(required) >= 2 or len(params) >= 2:
        return handler(config, new_name)
    if len(params) == 0:
        return handler()
    return handler(config)

def _run_bg(worker, on_ok, on_err):
    """Run ``worker`` off the UI thread; deliver the result via the main loop."""
    def target():
        try:
            result = worker()
        except Exception as exc:
            GLib.idle_add(on_err, exc)
            return
        GLib.idle_add(on_ok, result)

    start_daemon_thread(target)

def _open_profile_bundle(parent, on_picked):
    """Ask for a .isy profile bundle to import."""
    return file_dialogs.open_file(
        parent,
        "Import Browser Profile",
        filters=file_dialogs.project_filter(),
        on_picked=on_picked,
    )

def _save_profile_bundle(parent, initial_name, on_picked):
    """Ask where to export a profile bundle; ``on_picked(path)`` on success."""
    def on_saved(path):
        if not path.lower().endswith(".isy"):
            path += ".isy"
        on_picked(path)

    return file_dialogs.save_file(
        parent,
        "Export Browser Profile",
        filters=file_dialogs.project_filter(),
        initial_name=initial_name,
        on_picked=on_saved,
    )

def _fmt_size(num):
    try:
        num = float(num)
    except (TypeError, ValueError):
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.1f} {unit}" if unit != "B" else f"{int(num)} B"
        num /= 1024
    return f"{num:.1f} GB"

def _fmt_mtime(ts):
    import time
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts)))
    except (TypeError, ValueError, OSError):
        return "?"

def _toast(owner, message):
    """Show a toast on the main window reachable from a dialog."""
    win = getattr(owner, "main_window", None) \
        or getattr(owner, "parent_window", None)
    overlay = getattr(win, "toast_overlay", None)
    if overlay is not None:
        overlay.add_toast(Adw.Toast.new(message))
    else:
        print(message)


def toast_to_parent(owner, message):
    """Show a toast on the main window reachable from a dialog."""
    overlay = getattr(owner.parent_window, "toast_overlay", None)
    if overlay is not None:
        overlay.add_toast(Adw.Toast.new(message))
