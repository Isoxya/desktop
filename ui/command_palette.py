# -*- coding: utf-8 -*-
"""The command palette.

A panel that lies over the window: a field to write in and the list of what
can be done.  Nothing is done by it yet -- the commands are gathered for the
future -- but the way in and the way out are in place, and the field already
looks through what it is given.

The palette is closed by its own button, by the escape key, and by a click
anywhere away from it.
"""
from gi.repository import Gtk, Gdk, GLib


class CommandPaletteMixin:
    """Builds and drives the command palette."""

    # The commands the palette knows about.  It is empty for now: the
    # palette is the frame the commands will be found in.
    COMMANDS = ()

    def setup_command_palette(self, overlay):
        """Put the palette, and the sheet that closes it, over the window."""
        # The sheet lies over everything and takes the clicks that are not
        # meant for the palette: they close it.
        sheet = Gtk.Box()
        sheet.add_css_class("command-sheet")
        sheet.set_visible(False)
        click = Gtk.GestureClick()
        click.connect("pressed", self.on_command_sheet_clicked)
        sheet.add_controller(click)
        overlay.add_overlay(sheet)
        self.command_sheet = sheet
        self.command_sheet_click = click

        self.command_palette = self.build_command_palette()
        self.command_palette.set_visible(False)
        overlay.add_overlay(self.command_palette)

    def build_command_palette(self):
        """Build the panel that lies over the window."""
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        panel.add_css_class("command-palette")
        panel.set_valign(Gtk.Align.START)
        panel.set_halign(Gtk.Align.CENTER)
        panel.set_margin_top(48)
        panel.set_margin_start(12)
        panel.set_margin_end(12)
        panel.set_size_request(460, -1)

        # The field, with the magnifying glass at the start and the way out
        # at the end, both of them inside the field.
        self.command_entry = Gtk.Entry()
        self.command_entry.set_placeholder_text("Search commands…")
        self.command_entry.set_hexpand(True)
        self.command_entry.set_icon_from_icon_name(
            Gtk.EntryIconPosition.PRIMARY, "system-search-symbolic")
        self.command_close_icon = "window-close-symbolic"
        self.command_entry.set_icon_from_icon_name(
            Gtk.EntryIconPosition.SECONDARY, self.command_close_icon)
        self.command_entry.connect("icon-press",
                                   self.on_command_palette_icon_press)
        self.command_entry.connect("changed",
                                   self.on_command_palette_search)
        self.command_entry.connect("activate",
                                   self.on_command_palette_activate)

        # Escape takes the palette away again.
        keys = Gtk.EventControllerKey.new()
        keys.connect("key-pressed", self.on_command_palette_key_pressed)
        self.command_entry.add_controller(keys)

        # The field takes the cursor as soon as the palette is on screen.
        panel.connect("map", lambda *_: self._focus_command_entry())
        panel.append(self.command_entry)

        self.command_list = Gtk.ListBox()
        self.command_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.command_list.add_css_class("command-list")
        panel.append(self.command_list)

        self.command_note = Gtk.Label(label="")
        self.command_note.set_xalign(0.0)
        self.command_note.add_css_class("command-note")
        panel.append(self.command_note)

        return panel

    # -- opening and closing ------------------------------------------------- #
    def open_command_palette(self):
        """Show the palette and put the cursor in the field."""
        palette = getattr(self, "command_palette", None)
        if palette is None:
            return
        palette.set_visible(True)
        sheet = getattr(self, "command_sheet", None)
        if sheet is not None:
            sheet.set_visible(True)
        self.command_entry.set_text("")
        self.on_command_palette_search(self.command_entry)
        # The panel has to be on the screen before it can hold the cursor.
        self._focus_command_entry()
        GLib.idle_add(self._focus_command_entry)

    def close_command_palette(self):
        """Take the palette away again."""
        palette = getattr(self, "command_palette", None)
        if palette is not None:
            palette.set_visible(False)
        sheet = getattr(self, "command_sheet", None)
        if sheet is not None:
            sheet.set_visible(False)

    def toggle_command_palette(self):
        """Show the palette, or take it away again."""
        palette = getattr(self, "command_palette", None)
        if palette is None:
            return
        if palette.get_visible():
            self.close_command_palette()
        else:
            self.open_command_palette()

    def on_command_palette_icon_press(self, entry, icon_pos):
        """The cross in the field closes the palette."""
        if icon_pos == Gtk.EntryIconPosition.SECONDARY:
            self.close_command_palette()
            return True
        return False

    def on_command_sheet_clicked(self, gesture, n_press, x, y):
        """A click away from the palette closes it."""
        self.close_command_palette()

    # -- what is written ----------------------------------------------------- #
    def on_command_palette_search(self, entry):
        """Look at what was written and show what matches it."""
        written = entry.get_text().strip()
        looking = written.lower()
        matches = [command for command in self.COMMANDS
                   if looking in str(command.get("name", "")).lower()]

        while child := self.command_list.get_first_child():
            self.command_list.remove(child)
        for command in matches:
            self.command_list.append(self._build_command_row(command))

        if matches:
            self.command_note.set_visible(False)
        else:
            self.command_note.set_visible(True)
            if written:
                self.command_note.set_text(f"No command matches “{written}”.")
            else:
                self.command_note.set_text(
                    "There is nothing to run here yet.")
        return False

    def on_command_palette_activate(self, entry):
        """Run the command that is written out."""
        # There is nothing to run yet; the palette closes all the same.
        self.close_command_palette()

    def on_command_palette_key_pressed(self, controller, keyval, keycode, state):
        """Escape leaves the palette."""
        if keyval == Gdk.KEY_Escape:
            self.close_command_palette()
            return True
        return False

    def _build_command_row(self, command):
        """One command in the list."""
        row = Gtk.ListBoxRow()
        row.set_selectable(False)
        row.add_css_class("command-row")

        label = Gtk.Label(label=str(command.get("name", "")))
        label.set_xalign(0.0)
        row.set_child(label)
        return row

    def _focus_command_entry(self):
        """Put the cursor in the field of the palette."""
        entry = getattr(self, "command_entry", None)
        if entry is not None and entry.get_mapped():
            entry.grab_focus()
        return False
