# -*- coding: utf-8 -*-
"""Keyboard shortcuts settings page."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw

from webstudio.ui.dialog_helpers import _plain_row, _scroll_boxed_list


class KeyboardShortcutsDialog(Adw.Window):
    SHORTCUTS = [
        ("Ctrl + Z", "Undo last workflow or variable modification"),
        ("Ctrl + Y", "Redo last undone action"),
        ("Ctrl + C", "Copy currently focused action"),
        ("Ctrl + V", "Paste copied action into active workflow"),
        ("Ctrl + S", "Save workflow state to disk"),
        ("Ctrl + K", "Open the command palette"),
    ]

    def __init__(self, parent):
        super().__init__(transient_for=parent, modal=True)
        self.set_default_size(420, 500)
        self.set_title("Keyboard Shortcuts")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        toolbar_view.set_content(self.build_page())

    def build_page(self):
        """The shortcuts list, reusable by the Settings window."""
        page = Adw.PreferencesPage()

        group = Adw.PreferencesGroup()
        group.set_title("Keyboard Shortcuts")
        page.add(group)

        list_box = Gtk.ListBox()
        list_box.add_css_class("boxed-list")
        list_box.set_valign(Gtk.Align.START)

        for keys, desc in self.SHORTCUTS:
            list_box.append(_plain_row(title=keys, subtitle=desc))

        group.add(_scroll_boxed_list(list_box))
        return page
