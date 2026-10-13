# -*- coding: utf-8 -*-
"""The shared run status bar used by the editor and the project manager.

Both windows show the same run controls in the same order: Run/Stop, Pause,
Play Again, Retry/Skip recovery, and the live status text.  Keeping one
builder here means pause/stop/recovery cannot drift between the two surfaces.
"""

import time

from gi.repository import Adw, Gdk, Gtk

from webstudio.app.run_outcome import (
    FAILED, RUNNING, RUN_CLASSES, STOPPED, SUCCESS, class_for_outcome,
)
from webstudio.ui.shell.marquee import marquee_distance, marquee_offset


_OUTCOME_ICONS = {
    RUNNING: "media-playback-start-symbolic",
    SUCCESS: "object-select-symbolic",
    FAILED: "dialog-error-symbolic",
    STOPPED: "media-playback-stop-symbolic",
}

_OUTCOME_TOOLTIPS = {
    RUNNING: "The automation is running.",
    SUCCESS: "The last run finished successfully.",
    FAILED: "The last run failed.",
    STOPPED: "The last run was stopped.",
}


def _reset_marquee(scrolled):
    """Start the ticker from the beginning after its text changed."""
    scrolled._marquee_started = time.monotonic()


def _sync_marquee_text(scrolled, label):
    """Reset only when the line says something new, not on every counter."""
    text = label.get_text()
    previous = getattr(scrolled, "_marquee_text", "")
    scrolled._marquee_text = text
    if not previous or text[:24] != previous[:24]:
        _reset_marquee(scrolled)


def _marquee_frame(scrolled, _clock, label):
    """Scroll a label sideways when it is wider than its viewport."""
    try:
        adjustment = scrolled.get_hadjustment()
        if adjustment is None:
            return True
        text_width = adjustment.get_upper()
        view_width = adjustment.get_page_size()
        distance = marquee_distance(text_width, view_width)
        if distance <= 0:
            adjustment.set_value(0)
            return True
        started = getattr(scrolled, "_marquee_started", None)
        if started is None:
            started = time.monotonic()
            scrolled._marquee_started = started
        offset = marquee_offset(
            time.monotonic() - started, text_width, view_width)
        adjustment.set_value(offset)
    except Exception:
        # A ticker must never break the status bar.
        return True
    return True


def current_status_text(bar):
    """The text the shared bar is showing: a run/AI status or a command."""
    rows = (
        ("status_label", "status_marquee"),
        ("command_status_label", "command_status_marquee"),
    )
    for label_attribute, marquee_attribute in rows:
        label = getattr(bar, label_attribute, None)
        if label is None or not label.get_visible():
            continue
        marquee = getattr(bar, marquee_attribute, None)
        if marquee is not None and not marquee.get_visible():
            continue
        text = label.get_text()
        if str(text or "").strip():
            return text
    return ""


def copy_status_text(bar, display=None):
    """Copy the visible status-bar text and return what was copied."""
    text = current_status_text(bar)
    if not text:
        return ""
    if display is None:
        display = Gdk.Display.get_default()
    if display is not None:
        display.get_clipboard().set(text)
    return text


def _copy_status_clicked(host, display=None):
    """Handle a click on the status text or its surrounding free space."""
    bar = getattr(host, "status_bar_box", None)
    if bar is None or not copy_status_text(bar, display=display):
        return
    overlay = getattr(host, "toast_overlay", None)
    if overlay is not None:
        overlay.add_toast(Adw.Toast.new("Copied status to clipboard"))


def _status_bar_target_is_control(bar, target):
    """Whether ``target`` belongs to a button or to one of the text rows."""
    marquees = (
        getattr(bar, "status_marquee", None),
        getattr(bar, "command_status_marquee", None),
    )
    while target is not None and target is not bar:
        if isinstance(target, Gtk.Button) or target in marquees:
            return True
        target = target.get_parent()
    return False


def _status_bar_clicked(host, x, y, display=None):
    """Copy from the bar background, gaps, and padding, not from controls."""
    bar = getattr(host, "status_bar_box", None)
    if bar is None:
        return
    target = bar.pick(x, y, Gtk.PickFlags.DEFAULT)
    if _status_bar_target_is_control(bar, target):
        return
    _copy_status_clicked(host, display=display)


def _build_status_marquee(host, label, attribute):
    """Put ``label`` in a no-chrome viewport that can tick sideways."""
    scrolled = Gtk.ScrolledWindow()
    scrolled.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.NEVER)
    scrolled.set_propagate_natural_width(False)
    scrolled.set_hexpand(True)
    scrolled.set_vexpand(False)
    scrolled.add_css_class("status-marquee")
    scrolled.set_child(label)
    _reset_marquee(scrolled)
    label.connect(
        "notify::label",
        lambda _label, _pspec: _sync_marquee_text(scrolled, label))
    scrolled.connect("map", lambda _widget: _reset_marquee(scrolled))
    scrolled.add_tick_callback(_marquee_frame, label)
    copy_gesture = Gtk.GestureClick()
    copy_gesture.set_button(1)
    copy_gesture.connect(
        "released", lambda *_args: _copy_status_clicked(host))
    scrolled.add_controller(copy_gesture)
    setattr(host, attribute, scrolled)
    setattr(host.status_bar_box, attribute, scrolled)
    return scrolled


def _normalize(outcome):
    text = str(outcome or "").strip().lower()
    return text if text in RUN_CLASSES else RUNNING


def clear_status_bar_outcome(bar):
    """Remove any run-outcome tint from a shared status bar."""
    if bar is None:
        return
    for css_class in RUN_CLASSES.values():
        bar.remove_css_class(css_class)
    label = getattr(bar, "status_label", None)
    if label is not None:
        label.set_tooltip_text("")
    icon = getattr(bar, "status_outcome_icon", None)
    if icon is not None:
        icon.set_visible(False)


def set_status_bar_outcome(bar, outcome):
    """Paint ``bar`` for ``outcome`` and keep text, icon, and tooltip in sync.

    The class is always replaced, so a successful run cannot leave the error
    tint behind.  Colour is only a secondary signal: the icon and tooltip
    describe the same outcome without relying on it.
    """
    if bar is None:
        return
    outcome = _normalize(outcome)
    clear_status_bar_outcome(bar)
    bar.add_css_class(class_for_outcome(outcome))
    label = getattr(bar, "status_label", None)
    if label is not None:
        label.set_tooltip_text(_OUTCOME_TOOLTIPS[outcome])
    icon = getattr(bar, "status_outcome_icon", None)
    if icon is not None:
        icon.set_from_icon_name(_OUTCOME_ICONS[outcome])
        icon.set_visible(True)


def build_run_status_bar(host, *, include_commands=True, include_report=True,
                         include_history=True, include_debug=True):
    """Create the run status bar on ``host`` and return its container.

    ``host`` supplies the button handlers (``on_play_stop_clicked``,
    ``on_pause_clicked``, ``on_play_again_clicked``, the recovery handlers,
    and optionally the report/history/journal handlers).  Widgets are stored
    under the editor's attribute names so the runner can drive either window.
    """
    host.status_bar_box = Gtk.Box(
        orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    host.status_bar_box.add_css_class("status-bar")

    host.play_btn = Gtk.Button(label="Run Automation")
    host.play_btn.set_icon_name("media-playback-start-symbolic")
    host.play_btn.set_tooltip_text("Run the automation workflow")
    host.play_btn.add_css_class("suggested-action")
    host.play_btn.add_css_class("pill")
    host.play_btn.connect("clicked", host.on_play_stop_clicked)
    host.status_bar_box.append(host.play_btn)

    host.pause_btn = Gtk.Button(
        icon_name="media-playback-pause-symbolic")
    host.pause_btn.set_tooltip_text("Pause/Resume Execution")
    for css_class in ("flat", "circular", "status-square-button"):
        host.pause_btn.add_css_class(css_class)
    host.pause_btn.set_size_request(30, 30)
    host.pause_btn.set_sensitive(False)
    host.pause_btn.set_visible(False)
    host.pause_btn.connect("clicked", host.on_pause_clicked)
    host.status_bar_box.append(host.pause_btn)

    # After a successful run the pause button is replaced by this one,
    # while the red stop button turns into the "finish" button.
    host.play_again_btn = Gtk.Button(label="Play Again")
    host.play_again_btn.set_icon_name("media-playback-start-symbolic")
    host.play_again_btn.set_tooltip_text(
        "Run the workflow again from the start")
    host.play_again_btn.add_css_class("pill")
    host.play_again_btn.connect("clicked", host.on_play_again_clicked)
    host.play_again_btn.set_visible(False)
    host.status_bar_box.append(host.play_again_btn)

    # Recovery choices sit beside Pause and Stop, where the user is already
    # looking when a run stops.  They stay hidden until needed.
    host.recovery_box = Gtk.Box(
        orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    host.recovery_box.set_visible(False)
    host.retry_failed_btn = Gtk.Button(
        icon_name="view-refresh-symbolic")
    host.retry_failed_btn.set_tooltip_text(
        "Retry from the action that failed")
    for css_class in ("flat", "circular", "status-square-button"):
        host.retry_failed_btn.add_css_class(css_class)
    host.retry_failed_btn.set_size_request(30, 30)
    host.retry_failed_btn.connect(
        "clicked", host.on_retry_failed_clicked)
    host.recovery_box.append(host.retry_failed_btn)

    host.skip_failed_btn = Gtk.Button(
        icon_name="media-skip-forward-symbolic")
    host.skip_failed_btn.set_tooltip_text(
        "Skip the failed action and continue the run")
    for css_class in ("flat", "circular", "status-square-button"):
        host.skip_failed_btn.add_css_class(css_class)
    host.skip_failed_btn.set_size_request(30, 30)
    host.skip_failed_btn.connect(
        "clicked", host.on_skip_failed_clicked)
    host.recovery_box.append(host.skip_failed_btn)
    host.status_bar_box.append(host.recovery_box)

    if include_debug:
        # Debug controls appear only while paused at a breakpoint or step.
        host.debug_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        host.debug_box.add_css_class("debug-box")
        host.debug_box.set_visible(False)
        host.debug_continue_btn = host._debug_button(
            "media-playback-start-symbolic", "Continue (F5)", "continue")
        host.debug_box.append(host.debug_continue_btn)
        host.step_over_btn = host._debug_button(
            "go-down-symbolic", "Step Over (F10)", "over")
        host.debug_box.append(host.step_over_btn)
        host.step_into_btn = host._debug_button(
            "go-next-symbolic", "Step Into (F11)", "into")
        host.debug_box.append(host.step_into_btn)
        host.step_out_btn = host._debug_button(
            "go-up-symbolic", "Step Out (Shift+F11)", "out")
        host.debug_box.append(host.step_out_btn)
        host.status_bar_box.append(host.debug_box)

    host.status_outcome_icon = Gtk.Image()
    host.status_outcome_icon.set_pixel_size(14)
    host.status_outcome_icon.set_visible(False)
    host.status_bar_box.append(host.status_outcome_icon)

    host.status_label = Gtk.Label(label="Ready")
    host.status_label.set_halign(Gtk.Align.FILL)
    host.status_label.set_hexpand(True)
    # Short text is centred in the free space; text wider than the bar is
    # scrolled by the marquee viewport instead.
    host.status_label.set_xalign(0.5)
    host.status_label.set_single_line_mode(True)
    # The label keeps its whole text.  The viewport below decides whether it
    # fits or has to scroll, so no ellipsis is used here.
    host.status_label.set_wrap(False)
    host.status_bar_box.append(
        _build_status_marquee(host, host.status_label, "status_marquee"))

    # ``set_status_bar_outcome`` receives the bar, not the host, so keep the
    # pieces it updates reachable from the widget itself.
    host.status_bar_box.status_label = host.status_label
    host.status_bar_box.status_outcome_icon = host.status_outcome_icon

    if include_commands:
        # The newest command is always visible here.  The History button
        # reveals the full shared log, including commands from the AI and
        # dialogs, which never pass through the palette.
        host.command_status_label = Gtk.Label(
            label="No commands in session")
        host.command_status_label.add_css_class("command-status")
        host.command_status_label.add_css_class("dim-label")
        host.command_status_label.set_halign(Gtk.Align.FILL)
        host.command_status_label.set_hexpand(True)
        host.command_status_label.set_xalign(0.5)
        host.command_status_label.set_single_line_mode(True)
        host.command_status_label.set_wrap(False)
        host.command_status_label.set_tooltip_text(
            "Commands run by you, the AI, or a dialog appear here.")
        host.status_bar_box.append(
            _build_status_marquee(
                host, host.command_status_label, "command_status_marquee"))
        host.status_bar_box.command_status_label = host.command_status_label

    # The AI's retry/continue control belongs to the conversation, not to
    # the automation status bar.  It is built by the AI panel itself.


    if include_report:
        host.report_btn = Gtk.Button(
            icon_name="document-open-recent-symbolic")
        host.report_btn.add_css_class("flat")
        host.report_btn.set_tooltip_text("Show Run Report")
        host.report_btn.connect(
            "clicked", host.on_show_run_report_clicked)
        host.status_bar_box.append(host.report_btn)

    host.expand_journal_btn = Gtk.Button(icon_name="go-up-symbolic")
    host.expand_journal_btn.add_css_class("flat")
    host.expand_journal_btn.set_tooltip_text("Expand Journal")
    host.expand_journal_btn.connect(
        "clicked", host.on_expand_journal_clicked)
    host.status_bar_box.append(host.expand_journal_btn)

    if include_history:
        host.history_btn = Gtk.Button(
            icon_name="view-list-ordered-symbolic")
        host.history_btn.add_css_class("flat")
        host.history_btn.set_tooltip_text("Show Command History")
        host.history_btn.connect("clicked", host.on_command_history_clicked)
        host.status_bar_box.append(host.history_btn)

    # The text marquees handle clicks on the text itself.  This second
    # gesture covers the bar's padding and the gaps between the controls, so
    # every non-button part of the status bar copies the visible status.
    host.status_bar_box.set_tooltip_text("Click to copy the status text")
    host.status_bar_box.set_cursor_from_name("pointer")
    copy_gesture = Gtk.GestureClick()
    copy_gesture.set_button(1)
    copy_gesture.connect(
        "released",
        lambda _gesture, _n_press, x, y: _status_bar_clicked(host, x, y))
    host.status_bar_box.add_controller(copy_gesture)

    return host.status_bar_box


__all__ = [
    "build_run_status_bar", "clear_status_bar_outcome", "copy_status_text",
    "current_status_text", "set_status_bar_outcome",
]
