# -*- coding: utf-8 -*-
"""Clicking the shared status bar copies the text it is showing."""

import unittest

from tests.support import RecordingToastOverlay, require_gtk


@require_gtk
class StatusBarCopyLiveTest(unittest.TestCase):
    class Host:
        def __init__(self):
            self.toast_overlay = RecordingToastOverlay()

        def on_play_stop_clicked(self, *_args):
            pass

        def on_pause_clicked(self, *_args):
            pass

        def on_play_again_clicked(self, *_args):
            pass

        def on_retry_failed_clicked(self, *_args):
            pass

        def on_skip_failed_clicked(self, *_args):
            pass

        def on_expand_journal_clicked(self, *_args):
            pass

        def on_show_run_report_clicked(self, *_args):
            pass

        def on_command_history_clicked(self, *_args):
            pass

        def on_browser_log_clicked(self, *_args):
            pass

        def _debug_button(self, *_args):
            from gi.repository import Gtk
            return Gtk.Button()

    def setUp(self):
        from isoxya.ui.shell.status_bar import build_run_status_bar

        self.host = self.Host()
        self.bar = build_run_status_bar(self.host)

    def _display(self):
        class Clipboard:
            value = None

            def set(self, text):
                self.value = text

        class Display:
            def __init__(self):
                self.clipboard = Clipboard()

            def get_clipboard(self):
                return self.clipboard

        return Display()

    def test_the_bar_has_no_separate_outcome_icon(self):
        self.assertFalse(hasattr(self.host, "status_outcome_icon"))
        self.assertFalse(hasattr(self.bar, "status_outcome_icon"))

    def test_play_again_uses_the_replay_icon(self):
        self.assertEqual(
            self.host.play_again_btn.get_icon_name(),
            "view-refresh-symbolic")

    def test_visible_run_status_is_copied(self):
        from isoxya.ui.shell.status_bar import (
            copy_status_text, current_status_text,
        )

        self.host.status_label.set_text("Running: Fill the cart")
        self.host.status_label.set_visible(True)
        self.host.command_status_label.set_visible(False)
        display = self._display()

        self.assertEqual(
            current_status_text(self.bar), "Running: Fill the cart")
        self.assertEqual(
            copy_status_text(self.bar, display=display),
            "Running: Fill the cart")
        self.assertEqual(display.clipboard.value, "Running: Fill the cart")

    def test_visible_command_status_is_copied_when_the_run_is_idle(self):
        from isoxya.ui.shell.status_bar import current_status_text

        self.host.status_label.set_visible(False)
        self.host.command_status_label.set_text(
            "Command: select\\cssSelector\\button")
        self.host.command_status_label.set_visible(True)

        self.assertEqual(
            current_status_text(self.bar),
            "Command: select\\cssSelector\\button")

    def test_browser_status_uses_the_command_status_area(self):
        from isoxya.ui.browser.panel import BrowserPanelMixin
        from isoxya.ui.shell.status_bar import current_status_text

        self.host.status_label.set_visible(False)
        self.host.command_status_label.set_visible(True)
        BrowserPanelMixin._set_browser_status_text(
            self.host, "Page load complete")

        self.assertEqual(
            current_status_text(self.bar), "Page load complete")
        self.assertFalse(hasattr(self.host, "browser_status_lbl"))
        self.assertFalse(hasattr(self.host, "browser_status_marquee"))

    def test_the_status_text_and_its_free_space_are_clickable(self):
        from gi.repository import Gtk
        from isoxya.ui.shell.status_bar import _copy_status_clicked

        self.host.status_label.set_text("Ready")
        self.host.status_label.set_visible(True)
        self.host.command_status_label.set_visible(False)
        display = self._display()
        for widget in (self.host.status_marquee,
                       self.host.command_status_marquee, self.bar):
            model = widget.observe_controllers()
            click_gestures = [
                model.get_item(index)
                for index in range(model.get_n_items())
                if isinstance(model.get_item(index), Gtk.GestureClick)
            ]
            self.assertTrue(click_gestures)

        _copy_status_clicked(self.host, display=display)

        self.assertEqual(display.clipboard.value, "Ready")
        self.assertIn(
            "Copied status to clipboard", self.host.toast_overlay.messages)

    def test_a_user_facing_error_keeps_the_status_bar_neutral(self):
        from isoxya.ui.shell.errors import report_status_error

        report_status_error(
            self.host, "Could not save the project", heading="Save Failed")

        self.assertEqual(
            self.host.status_label.get_text(),
            "Save Failed: Could not save the project")
        self.assertFalse(self.host.status_bar_box.has_css_class("run-failed"))
        self.assertTrue(self.host.status_label.get_visible())
        self.assertFalse(self.host.command_status_label.get_visible())

    def test_a_run_failure_still_tints_the_status_bar(self):
        from isoxya.ui.shell.errors import report_status_error

        report_status_error(
            self.host, "Execution failed: boom",
            heading="Execution Failed", run_failure=True)

        self.assertTrue(self.host.status_bar_box.has_css_class("run-failed"))

    def test_error_toast_reports_and_shows_the_message(self):
        from isoxya.ui.shell.errors import show_error_toast

        show_error_toast(self.host, "Could not delete the variable")

        self.assertFalse(self.host.status_bar_box.has_css_class("run-failed"))
        self.assertIn(
            "Could not delete the variable", self.host.toast_overlay.messages)

    def test_idle_error_keeps_the_status_row_on_screen(self):
        from gi.repository import Gtk
        from isoxya.ui.shell.runner import WindowRunnerMixin

        class Host:
            is_running = False
            _ai_status_text = ""
            _status_error_text = "Could not open the project"
            status_label = Gtk.Label()
            status_marquee = Gtk.ScrolledWindow()
            command_status_label = Gtk.Label()
            command_status_marquee = Gtk.ScrolledWindow()

        host = Host()
        host.status_label.set_visible(False)
        host.status_marquee.set_visible(False)
        host.command_status_label.set_visible(True)
        host.command_status_marquee.set_visible(True)

        WindowRunnerMixin._sync_status_bar_mode(host)

        self.assertTrue(host.status_label.get_visible())
        self.assertTrue(host.status_marquee.get_visible())
        self.assertFalse(host.command_status_label.get_visible())
        self.assertFalse(host.command_status_marquee.get_visible())

    def test_buttons_are_not_treated_as_copy_background(self):
        from isoxya.ui.shell.status_bar import _status_bar_target_is_control

        self.assertTrue(
            _status_bar_target_is_control(self.bar, self.host.play_btn))
        self.assertTrue(
            _status_bar_target_is_control(self.bar, self.host.status_marquee))
        self.assertFalse(
            _status_bar_target_is_control(self.bar, self.bar))

    def test_the_bars_padding_and_gaps_also_copy(self):
        from gi.repository import GLib, Gtk
        from isoxya.ui.shell.status_bar import (
            _status_bar_clicked, _status_bar_target_is_control,
        )

        window = Gtk.Window()
        window.set_default_size(800, 120)
        window.set_child(self.bar)
        window.present()
        context = GLib.MainContext.default()
        for _index in range(20):
            context.iteration(False)

        self.host.status_label.set_text("Ready")
        self.host.status_label.set_visible(True)
        self.host.command_status_label.set_visible(False)
        display = self._display()
        point = None
        for x in range(0, self.bar.get_width(), 8):
            for y in range(0, self.bar.get_height(), 8):
                target = self.bar.pick(x, y, Gtk.PickFlags.DEFAULT)
                if not _status_bar_target_is_control(self.bar, target):
                    point = (x, y)
                    break
            if point is not None:
                break
        self.assertIsNotNone(point)

        try:
            _status_bar_clicked(self.host, *point, display=display)
        finally:
            window.destroy()

        self.assertEqual(display.clipboard.value, "Ready")
        self.assertIn(
            "Copied status to clipboard", self.host.toast_overlay.messages)


if __name__ == "__main__":
    unittest.main()
