# -*- coding: utf-8 -*-
"""The status bar and the shared command log."""

from gi.repository import Gtk, Adw

from webstudio.app.events import LogAppend
from webstudio.app.logging import log_timestamp


class WindowStatusMixin:
    def log_message(self, msg):
        full_line = log_timestamp() + msg
        self.ui_queue.put(LogAppend(full_line))

    def on_expand_log_clicked(self, button):
        self.show_center_view("actions")
        current_vis = self.log_revealer.get_reveal_child()
        self.log_revealer.set_reveal_child(not current_vis)
        if not current_vis:
            self.expand_log_btn.set_icon_name("go-down-symbolic")
            self.expand_log_btn.set_tooltip_text("Collapse Log")
        else:
            self.expand_log_btn.set_icon_name("go-up-symbolic")
            self.expand_log_btn.set_tooltip_text("Expand Log")
