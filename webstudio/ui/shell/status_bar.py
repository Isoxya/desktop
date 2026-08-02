# -*- coding: utf-8 -*-
"""The shared run status bar used by the editor and the project manager.

Both windows show the same run controls in the same order: Run/Stop, Pause,
Play Again, Retry/Skip recovery, and the live status text.  Keeping one
builder here means pause/stop/recovery cannot drift between the two surfaces.
"""

from gi.repository import Gtk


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

    host.status_label = Gtk.Label(label="Ready")
    host.status_label.set_halign(Gtk.Align.START)
    host.status_label.set_hexpand(True)
    host.status_label.set_ellipsize(3)
    host.status_label.set_single_line_mode(True)
    host.status_label.set_max_width_chars(32)
    host.status_bar_box.append(host.status_label)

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
        host.command_status_label.set_ellipsize(3)
        host.command_status_label.set_single_line_mode(True)
        host.command_status_label.set_max_width_chars(32)
        host.command_status_label.set_tooltip_text(
            "Commands run by you, the AI, or a dialog appear here.")
        host.status_bar_box.append(host.command_status_label)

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

    return host.status_bar_box


__all__ = ["build_run_status_bar"]
