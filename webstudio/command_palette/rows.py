# -*- coding: utf-8 -*-
"""Rows of the command palette: suggestions and the run row."""

from gi.repository import Gtk, Gdk, Pango

from webstudio.command_engine.language import (
    SEPARATOR, ends_with_separator, without_trailing_separator,
)


class CommandRowsMixin:
    """Build and handle the rows a palette search shows."""

    def _build_run_row(self, written):
        """The row that runs what has been written."""
        row = Gtk.ListBoxRow()
        row.set_selectable(False)
        # Running is not a piece to write: the click carries the line out
        # itself, so the row does not take part in the list's selection.
        row.set_activatable(False)
        row.add_css_class("command-row")
        row.add_css_class("command-row-run")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title = Gtk.Label(label=f"Run: {written}")
        title.set_xalign(0.0)
        title.add_css_class("command-syntax")
        box.append(title)

        note = Gtk.Label(label="Press Enter or click to carry this out.")
        note.set_xalign(0.0)
        note.add_css_class("command-note")
        box.append(note)

        row.set_child(box)
        row.set_cursor_from_name("pointer")
        row.set_tooltip_text("Click to run this command.")

        click = Gtk.GestureClick()
        click.set_button(Gdk.BUTTON_PRIMARY)
        click.connect("pressed", self.on_command_run_row_pressed, written)
        row.add_controller(click)
        return row

    def _build_entry_row(self, label, detail, insert):
        """One thing that can be written."""
        row = Gtk.ListBoxRow()
        row.set_activatable(True)
        row.add_css_class("command-row")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title = Gtk.Label(label=str(label))
        title.set_xalign(0.0)
        title.add_css_class("heading")
        box.append(title)

        if detail:
            note = Gtk.Label(label=str(detail))
            note.set_xalign(0.0)
            note.add_css_class("command-note")
            note.set_ellipsize(Pango.EllipsizeMode.END)
            box.append(note)

        row.set_child(box)

        # Picking a thing writes it into the line, so that it can be
        # finished by hand.  The press is caught here, and the row is
        # activatable as well, so that the keyboard does the same.
        click = Gtk.GestureClick()
        click.connect("pressed", self.on_command_row_pressed, str(label),
                      str(insert))
        row.add_controller(click)
        row.connect("activate", self.on_command_row_activated, str(label),
                    str(insert))
        return row

    def on_command_row_pressed(self, _gesture, _n_press, x, y, label, insert):
        """A thing that is picked writes itself into the line."""
        self._write_command_piece(label, insert)

    def on_command_run_row_pressed(self, _gesture, _n_press, x, y, written):
        """A click on the row that offers to run the line carries it out."""
        if not written:
            return
        if self.run_command(written):
            self.close_command_palette()

    def on_command_row_activated(self, row, label, insert):
        """A thing that is picked writes itself into the line."""
        self._write_command_piece(label, insert)

    def _write_command_piece(self, label, insert):
        """Put a piece of the command line into the field.

        The piece being typed is replaced; when the line is between pieces,
        the new one is appended.  Picking the same thing twice (the row fires
        both a press and an activate) changes nothing.
        """
        insert = str(insert or "")
        if not insert:
            return

        line = self.command_entry.get_text().strip()
        if line and (line == insert
                     or line.endswith(SEPARATOR + insert)
                     or line.endswith(insert)):
            return

        if not line:
            new_line = insert
        else:
            # Replace the argument being typed, not the last piece after a
            # separator: a value may hold separators of its own.
            committed, current = self._line_arguments(line)
            prefix = SEPARATOR.join(argument["raw"]
                                    for argument in committed)
            piece = insert
            typed = without_trailing_separator(insert)
            if current is not None and current["raw"] in (insert, typed):
                # What was typed is already this: only the separator in
                # front of the next piece is still missing.
                piece = current["raw"] + (
                    SEPARATOR if ends_with_separator(insert) else "")
            new_line = (prefix + SEPARATOR if prefix else "") + piece

        if new_line == line:
            return
        self.command_entry.set_text(new_line)
        # Setting the text and taking the cursor back can select the whole
        # line, so typing would replace the command that was just built.
        # Put the cursor at the end and leave nothing selected.
        self.command_entry.grab_focus_without_selecting()
        self.command_entry.set_position(-1)
        self.command_entry.select_region(-1, -1)
