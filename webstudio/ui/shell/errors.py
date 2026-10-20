# -*- coding: utf-8 -*-
"""Show user-facing errors in the shared status bar.

Every surface that tells the user something went wrong should also leave that
message on the status bar.  The helper keeps the resolution rules in one place:
dialogs point at their own window, settings pages point at their host, and the
editor and the project manager expose the same status-bar attributes.
"""

from gi.repository import Adw

from webstudio.app.run_outcome import FAILED
from webstudio.secrets import redact_text
from webstudio.ui.shell.status_bar import (
    clear_status_bar_outcome, set_status_bar_outcome,
)


def _error_host(owner):
    """Find the nearest window that owns a status bar."""
    seen = set()
    current = owner
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if (getattr(current, "status_bar_box", None) is not None
                and getattr(current, "status_label", None) is not None):
            return current

        candidates = []
        for attribute in ("parent_window", "main_window", "settings_window"):
            candidate = getattr(current, attribute, None)
            if candidate is not None:
                candidates.append(candidate)
        transient = getattr(current, "get_transient_for", None)
        if callable(transient):
            try:
                candidate = transient()
            except Exception:
                candidate = None
            if candidate is not None:
                candidates.append(candidate)
        root = getattr(current, "get_root", None)
        if callable(root):
            try:
                candidate = root()
            except Exception:
                candidate = None
            if candidate is not None:
                candidates.append(candidate)

        if not candidates:
            application = getattr(current, "get_application", None)
            if callable(application):
                try:
                    app = application()
                except Exception:
                    app = None
                candidate = getattr(app, "_main_window", None)
                if candidate is not None:
                    candidates.append(candidate)

        current = next(
            (candidate for candidate in candidates
             if id(candidate) not in seen),
            None,
        )
    return None


def _status_text(message, heading=""):
    """One line that fits the status-bar label and its ticker."""
    text = " ".join(redact_text(str(message or "")).split())
    heading = " ".join(redact_text(str(heading or "")).split())
    if heading and text and heading.lower() not in text.lower():
        text = f"{heading}: {text}"
    elif heading and not text:
        text = heading
    return text or "An error occurred."


def _show_status_line(host):
    """Make the error line the visible half of the shared bar."""
    sync = getattr(host, "_sync_status_bar_mode", None)
    if callable(sync):
        sync()
        return
    for attribute in ("status_label", "status_marquee"):
        widget = getattr(host, attribute, None)
        if widget is not None:
            widget.set_visible(True)
    for attribute in ("command_status_label", "command_status_marquee"):
        widget = getattr(host, attribute, None)
        if widget is not None:
            widget.set_visible(False)


def report_status_error(owner, message, heading="", *, run_failure=False):
    """Put ``message`` on the nearest status bar and return the text shown.

    Only a failure that ends an automation run tints the bar red.  Errors from
    editing, commands, settings, and other idle actions still replace the
    status text, but leave the bar in its normal neutral state.
    """
    host = _error_host(owner)
    if host is None:
        return ""
    text = _status_text(message, heading)
    host._status_error_text = text
    label = getattr(host, "status_label", None)
    if label is not None:
        label.set_text(text)
    bar = getattr(host, "status_bar_box", None)
    if run_failure:
        set_status_bar_outcome(bar, FAILED)
    else:
        clear_status_bar_outcome(bar)
    if label is not None:
        # The outcome tooltip says "last run failed", which would be wrong for
        # a save, settings or profile error.  Name the actual problem instead.
        label.set_tooltip_text(text)
    _show_status_line(host)
    return text


def clear_status_error(owner, sync=True):
    """Drop a status-bar error when newer activity replaces it."""
    host = _error_host(owner)
    if host is None:
        return False
    had_error = bool(str(getattr(host, "_status_error_text", "") or ""))
    host._status_error_text = ""
    if had_error:
        clear_status_bar_outcome(getattr(host, "status_bar_box", None))
        label = getattr(host, "status_label", None)
        if (label is not None
                and not getattr(host, "is_running", False)
                and not str(getattr(host, "_ai_status_text", "") or "").strip()):
            label.set_text("Ready")
    if sync:
        _show_status_line(host)
    return had_error


def _toast_overlay(owner):
    overlay = getattr(owner, "toast_overlay", None)
    if overlay is not None:
        return overlay
    host = _error_host(owner)
    return getattr(host, "toast_overlay", None)


def show_error_toast(owner, message):
    """Report an error on the status bar and show the same message as a toast."""
    report_status_error(owner, message)
    overlay = _toast_overlay(owner)
    if overlay is not None:
        overlay.add_toast(Adw.Toast.new(redact_text(str(message or ""))))
    return True


__all__ = [
    "clear_status_error", "report_status_error", "show_error_toast",
]
