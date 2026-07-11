# -*- coding: utf-8 -*-
"""The status bar and the run-journal revealer."""

from webstudio.app.events import JournalMessage
from webstudio.app.logging import log_timestamp


class WindowStatusMixin:
    def log_message(self, msg):
        full_line = log_timestamp() + msg
        self.ui_queue.put(JournalMessage(full_line))

    def on_expand_journal_clicked(self, button):
        self.show_center_view("actions")
        current_vis = self.journal_revealer.get_reveal_child()
        self.journal_revealer.set_reveal_child(not current_vis)
        if not current_vis:
            self.expand_journal_btn.set_icon_name("go-down-symbolic")
            self.expand_journal_btn.set_tooltip_text("Collapse Journal")
        else:
            self.expand_journal_btn.set_icon_name("go-up-symbolic")
            self.expand_journal_btn.set_tooltip_text("Expand Journal")
