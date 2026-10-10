# -*- coding: utf-8 -*-
"""The dialog that edits one AI mode's system prompt."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk
from webstudio.ui.key_handling import close_on_escape


class PromptEditorDialog(Adw.Window):
    """Edit a mode's base system prompt.

    The dialog follows the action editor: a header bar, a scrolled editor, and
    a footer with Reset, Cancel, and Save. The generated current-context block
    is appended when a request is built, so it is not shown here.
    """

    def __init__(self, parent, mode, text, default_text, on_save):
        super().__init__(transient_for=parent, modal=True)
        close_on_escape(self)
        self.mode = "agent" if str(mode).lower() == "agent" else "build"
        self.default_text = str(default_text or "")
        self.on_save = on_save
        self._loading = False

        title = ("Agent Mode Prompt" if self.mode == "agent"
                 else "Build Mode Prompt")
        self.set_title(title)
        self.set_default_size(760, 720)
        self.set_size_request(560, 420)

        toolbar = Adw.ToolbarView()
        self.set_content(toolbar)
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title=title, subtitle=""))
        toolbar.add_top_bar(header)

        toolbar.set_content(self._build_editor())

        self._build_footer(toolbar)
        self._set_text(text)
        self._update_state()

    # -- layout --------------------------------------------------------------- #
    def _build_editor(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.set_margin_top(18)
        page.set_margin_bottom(18)
        page.set_margin_start(18)
        page.set_margin_end(18)

        self.status_label = Gtk.Label(xalign=0)
        self.status_label.add_css_class("dim-label")
        self.status_label.set_wrap(True)
        page.append(self.status_label)

        hint = Gtk.Label(
            label=("This is the base prompt for this mode. The current "
                   "project and browser state is appended automatically."),
            xalign=0,
        )
        hint.set_wrap(True)
        hint.add_css_class("dim-label")
        hint.add_css_class("caption")
        page.append(hint)

        self.text_view = Gtk.TextView()
        self.text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.text_view.set_monospace(False)
        self.text_view.set_top_margin(10)
        self.text_view.set_bottom_margin(10)
        self.text_view.set_left_margin(12)
        self.text_view.set_right_margin(12)
        self.buffer = self.text_view.get_buffer()
        self.buffer.connect("changed", self._on_text_changed)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_child(self.text_view)
        scrolled.add_css_class("code-editor-frame")
        page.append(scrolled)
        return page

    def _build_footer(self, toolbar):
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        bar.set_margin_top(12)
        bar.set_margin_bottom(16)
        bar.set_margin_start(24)
        bar.set_margin_end(24)

        self.reset_button = Gtk.Button(label="Reset to Default")
        self.reset_button.add_css_class("flat")
        self.reset_button.connect("clicked", self._on_reset)
        bar.append(self.reset_button)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        bar.append(spacer)

        cancel = Gtk.Button(label="Cancel")
        cancel.add_css_class("flat")
        cancel.set_size_request(100, -1)
        cancel.connect("clicked", lambda _button: self.close())
        bar.append(cancel)

        save = Gtk.Button(label="Save")
        save.add_css_class("suggested-action")
        save.add_css_class("action-dialog-primary")
        save.set_size_request(120, -1)
        save.connect("clicked", self._on_save)
        bar.append(save)

        footer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        footer.append(Gtk.Separator())
        footer.append(bar)
        toolbar.add_bottom_bar(footer)

    # -- text ----------------------------------------------------------------- #
    def _get_text(self):
        return self.buffer.get_text(
            self.buffer.get_start_iter(), self.buffer.get_end_iter(), True)

    def _set_text(self, text):
        self._loading = True
        try:
            self.buffer.set_text(str(text or ""))
        finally:
            self._loading = False
        self._update_state()

    def _on_text_changed(self, _buffer):
        if self._loading:
            return
        self._update_state()

    def _is_default(self):
        text = self._get_text().strip()
        return not text or text == self.default_text.strip()

    def _update_state(self):
        if self._is_default():
            self.status_label.set_text("Using the built-in default.")
        else:
            self.status_label.set_text(
                "Customized. Reset to Default restores the built-in prompt.")
        self.reset_button.set_sensitive(not self._is_default())

    # -- actions -------------------------------------------------------------- #
    def _on_reset(self, _button):
        self._set_text(self.default_text)
        self.text_view.grab_focus()

    def _on_save(self, _button):
        text = self._get_text()
        saved = "" if text.strip() == self.default_text.strip() else text
        if callable(self.on_save):
            self.on_save(saved)
        self.close()
