# -*- coding: utf-8 -*-
"""Dialog used by the runtime to ask the user for input."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw
from webstudio.ui.key_handling import close_on_escape


class UserPromptDialog(Adw.Window):
    def __init__(self, parent, prompt_title, prompt_message, on_submitted):
        super().__init__(transient_for=parent, modal=True)
        close_on_escape(self)
        self.on_submitted = on_submitted
        self._submitted = False
        self.connect("close-request", self._on_close_request)
        self.set_default_size(380, 220)
        self.set_title(prompt_title or "User Input Required")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        content_box.set_margin_top(20)
        content_box.set_margin_bottom(20)
        content_box.set_margin_start(20)
        content_box.set_margin_end(20)
        toolbar_view.set_content(content_box)

        lbl = Gtk.Label(label=prompt_message or "Please provide input:")
        lbl.set_halign(Gtk.Align.START)
        lbl.set_wrap(True)
        content_box.append(lbl)

        self.entry = Gtk.Entry()
        self.entry.set_hexpand(True)
        self.entry.connect("activate", self.on_submit_clicked)
        content_box.append(self.entry)

        submit_btn = Gtk.Button(label="Submit Input")
        submit_btn.add_css_class("suggested-action")
        submit_btn.add_css_class("pill")
        submit_btn.set_margin_top(8)
        submit_btn.connect("clicked", self.on_submit_clicked)
        content_box.append(submit_btn)

    def _on_close_request(self, window):
        # Closing without submitting must still release the worker thread waiting for an answer.
        if not self._submitted:
            self._submitted = True
            self.on_submitted("")
        return False

    def on_submit_clicked(self, button):
        if self._submitted:
            return
        self._submitted = True
        self.on_submitted(self.entry.get_text())
        self.close()
