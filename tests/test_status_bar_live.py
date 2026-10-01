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

        def _debug_button(self, *_args):
            from gi.repository import Gtk
            return Gtk.Button()

    def setUp(self):
        from webstudio.ui.shell.status_bar import build_run_status_bar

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

    def test_visible_run_status_is_copied(self):
        from webstudio.ui.shell.status_bar import (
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
        from webstudio.ui.shell.status_bar import current_status_text

        self.host.status_label.set_visible(False)
        self.host.command_status_label.set_text(
            "Command: select\\cssSelector\\button")
        self.host.command_status_label.set_visible(True)

        self.assertEqual(
            current_status_text(self.bar),
            "Command: select\\cssSelector\\button")

    def test_the_status_text_and_its_free_space_are_clickable(self):
        from gi.repository import Gtk
        from webstudio.ui.shell.status_bar import _copy_status_clicked

        self.host.status_label.set_text("Ready")
        self.host.status_label.set_visible(True)
        self.host.command_status_label.set_visible(False)
        display = self._display()
        for attribute in ("status_marquee", "command_status_marquee"):
            scrolled = getattr(self.host, attribute)
            model = scrolled.observe_controllers()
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


if __name__ == "__main__":
    unittest.main()
