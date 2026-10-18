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

from webstudio.ai.ui.panel import AIPanelMixin
from webstudio.ui.panels.actions import ActionPanelMixin
from webstudio.ui.panels.variables import VariablePanelMixin
from webstudio.ui.shell.build import WindowBuildMixin
from webstudio.ui.shell.closing import WindowClosingMixin
from webstudio.ui.shell.layout import WindowLayoutMixin
from webstudio.ui.shell.library_panel import WindowLibraryPanelMixin
from webstudio.ui.shell.local_subflows import WindowLocalSubflowsMixin
from webstudio.ui.shell.lock import WindowLockMixin
from webstudio.ui.shell.session import WindowSessionMixin
from webstudio.ui.shell.subflow_settings import WindowSubflowSettingsMixin
from webstudio.ui.shell.status import WindowStatusMixin
from webstudio.ui.shell.history import WindowHistoryMixin
from webstudio.ui.shell.journal import WindowJournalMixin
from webstudio.ui.shell.journal_view import WindowJournalViewMixin
from webstudio.ui.shell.report import WindowReportMixin
from webstudio.ui.shell.run_host import WindowRunHostMixin
from webstudio.ui.shell.runner import WindowRunnerMixin
from webstudio.ui.shell.sidebar import WindowSidebarMixin
from webstudio.browser.ui.panel import BrowserPanelMixin
from webstudio.browser.ui.profiles import BrowserProfilesMixin
from webstudio.browser.ui.recorder import BrowserRecorderMixin
from webstudio.browser.ui.tabs import BrowserTabsMixin
from webstudio.command_palette.panel import CommandPaletteMixin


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
        BrowserTabsMixin,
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
        self.set_title("WebStudio")

        self.has_unsaved_changes = False
        self.connect("close-request", self.on_close_request)

        # The AI conversation and the unfinished agent run belong to the
        # project.  They exist before the panel is built so it can show the
        # saved conversation immediately.
        self.ai_chat = []
        self.ai_run = None
        self.ai_mode = "build"
        self.ai_auto_approve_edits = False
        self._ai_approval_waiters = {}
        self._ai_answer_waiters = {}
        self._ai_run_id = 0

        self._build_window_shell()
        self._build_window_header()
        self._build_window_content()
        self._finish_window_setup()
