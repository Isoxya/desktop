# -*- coding: utf-8 -*-
"""The window class.

The window is a composition root: the shell, the panels, the browser, the
command palette and the session each own their part.  This file only brings
the mixins together and starts the build.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw

from isoxya.ui.ai.panel import AIPanelMixin
from isoxya.ui.panels.actions import ActionPanelMixin
from isoxya.ui.panels.variables import VariablePanelMixin
from isoxya.ui.shell.build import WindowBuildMixin
from isoxya.ui.shell.closing import WindowClosingMixin
from isoxya.ui.shell.layout import WindowLayoutMixin
from isoxya.ui.shell.library_panel import WindowLibraryPanelMixin
from isoxya.ui.shell.local_subflows import WindowLocalSubflowsMixin
from isoxya.ui.shell.lock import WindowLockMixin
from isoxya.ui.shell.session import WindowSessionMixin
from isoxya.ui.shell.subflow_settings import WindowSubflowSettingsMixin
from isoxya.ui.shell.status_bar import WindowStatusMixin
from isoxya.ui.shell.history import WindowHistoryMixin
from isoxya.ui.shell.journal import WindowJournalMixin
from isoxya.ui.shell.journal_view import WindowJournalViewMixin
from isoxya.ui.shell.report import WindowReportMixin
from isoxya.ui.shell.run_host import WindowRunHostMixin
from isoxya.ui.shell.runner import WindowRunnerMixin
from isoxya.ui.shell.sidebar import WindowSidebarMixin
from isoxya.ui.browser.coordinate_overlay import (
    BrowserCoordinateOverlayMixin,
)
from isoxya.ui.browser.devtools import BrowserDevtoolsMixin
from isoxya.ui.browser.panel import BrowserPanelMixin
from isoxya.ui.browser.profiles import BrowserProfilesMixin
from isoxya.ui.browser.recorder import BrowserRecorderMixin
from isoxya.ui.browser.tabs import BrowserTabsMixin
from isoxya.ui.browser.viewport import BrowserViewportMixin
from isoxya.ui.palette.panel import CommandPaletteMixin


class MyAppWindow(
        Adw.ApplicationWindow,
        WindowBuildMixin,
        WindowLayoutMixin,
        WindowSessionMixin,
        WindowClosingMixin,
        WindowLocalSubflowsMixin,
        WindowLibraryPanelMixin,
        WindowSubflowSettingsMixin,
        WindowStatusMixin,
        WindowLockMixin,
        ActionPanelMixin,
        VariablePanelMixin,
        BrowserPanelMixin,
        BrowserProfilesMixin,
        BrowserRecorderMixin,
        BrowserCoordinateOverlayMixin,
        BrowserDevtoolsMixin,
        BrowserTabsMixin,
        BrowserViewportMixin,
        WindowJournalMixin,
        WindowJournalViewMixin,
        WindowReportMixin,
        WindowRunHostMixin,
        WindowRunnerMixin,
        WindowSidebarMixin,
        WindowHistoryMixin,
        AIPanelMixin,
        CommandPaletteMixin):
    """The application window, assembled from one mixin per concern."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.set_default_size(
            self.ACTIONS_MIN_WIDTH + self.BROWSER_SIDEBAR_MIN_WIDTH, 750)
        self.set_size_request(self.ACTIONS_MIN_WIDTH, 400)
        self.set_title("Isoxya")

        self.has_unsaved_changes = False
        self.connect("close-request", self.on_close_request)

        # The AI conversation and the unfinished agent run belong to the
        # project.  They exist before the panel is built so it can show the
        # saved conversation immediately.
        self.ai_chat = []
        self.ai_run = None
        self.ai_mode = "build"
        self._ai_approval_waiters = {}
        self._ai_answer_waiters = {}
        self._ai_run_id = 0

        self._build_window_shell()
        self._build_window_header()
        self._build_window_content()
        self._finish_window_setup()
