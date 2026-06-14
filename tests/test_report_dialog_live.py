# -*- coding: utf-8 -*-
"""Live GTK check for paged run reports; run with WEBSTUDIO_GTK_TESTS=1."""

import os
import unittest

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

from webstudio.actions.runtime.execution.report import RunReport  # noqa: E402
from webstudio.ui.shell.report import (  # noqa: E402
    REPORT_PAGE_SIZE, WindowReportMixin,
)


def _walk(widget):
    yield widget
    child = widget.get_first_child()
    while child is not None:
        yield from _walk(child)
        child = child.get_next_sibling()


@unittest.skipUnless(
    os.environ.get("WEBSTUDIO_GTK_TESTS") == "1",
    "set WEBSTUDIO_GTK_TESTS=1 where GTK 4 and libadwaita are installed",
)
class ReportDialogLiveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            Gtk.init()
        except Exception as exc:  # pragma: no cover - environment gated
            raise unittest.SkipTest("GTK is not available: %s" % exc)

    def setUp(self):
        class ReportWindow(WindowReportMixin, Gtk.Window):
            def __init__(self):
                Gtk.Window.__init__(self)
                self.set_opacity(0.0)
                self._report_dialog = None
                self.run_ui_parent = None
                self.state_file_path = None
                self.is_running = False
                self._journal_enabled = lambda: False
                self.run_failed_pending = False
                self.failed_run_index = None

        self.window = ReportWindow()
        self.window.present()
        self.addCleanup(self._destroy)

    def _destroy(self):
        dialog = getattr(self.window, "_report_dialog", None)
        if dialog is not None:
            try:
                dialog.destroy()
            except Exception:
                pass
        try:
            self.window.destroy()
        except Exception:
            pass

    @staticmethod
    def _report(count):
        report = RunReport(
            "", "demo", "hash-1", "live-report", count, durable=False)
        report.start({})
        for index in range(count):
            report.action_started(
                index, {"id": f"a{index}", "name": "Open_URL"})
            report.action_finished(index)
        report.finish("success")
        return report

    def _dialog_parts(self, dialog):
        list_box = None
        button = None
        for widget in _walk(dialog):
            if (isinstance(widget, Gtk.ListBox)
                    and widget.has_css_class("report-actions")):
                list_box = widget
            if (isinstance(widget, Gtk.Button)
                    and widget.get_label() == "Show more actions"):
                button = widget
        self.assertIsNotNone(list_box)
        self.assertIsNotNone(button)
        return list_box, button

    @staticmethod
    def _rows(list_box):
        return sum(1 for widget in _walk(list_box)
                   if isinstance(widget, Gtk.ListBoxRow))

    def test_dialog_pages_a_large_report(self):
        total = REPORT_PAGE_SIZE * 2 + 5
        report = self._report(total)
        self.window._present_run_report_dialog(report)
        dialog = self.window._report_dialog
        self.assertIsNotNone(dialog)
        dialog.set_opacity(0.0)

        list_box, button = self._dialog_parts(dialog)
        self.assertEqual(self._rows(list_box), REPORT_PAGE_SIZE)
        self.assertTrue(button.get_visible())

        button.emit("clicked")
        self.assertEqual(self._rows(list_box), REPORT_PAGE_SIZE * 2)
        self.assertTrue(button.get_visible())

        button.emit("clicked")
        self.assertEqual(self._rows(list_box), total)
        self.assertFalse(button.get_visible())


if __name__ == "__main__":
    unittest.main()
