# -*- coding: utf-8 -*-
r"""The command palette panel.

A panel that lies over the window: a field to write in and the list of the
commands that can be written.  A command is a line of text, and every
command the editor can do by hand can be done here by writing it::

    actions\add\<Action>\<setting>=<value>

The palette is closed by its own button, by the escape key, and by a click
anywhere away from it.
"""

import copy

from gi.repository import Gtk, Gdk, GLib, Adw

from isoxya.app.session import command_target
from isoxya.command_engine.engine import carry_out
from isoxya.command_engine.language import CommandError
from isoxya.command_engine.outcomes import CommandOutcome
from isoxya.ui.palette.completions import CommandCompletionsMixin
from isoxya.ui.palette.rows import CommandRowsMixin
from isoxya.ui.shell.errors import report_status_error

from isoxya.ui.icons import Icon


class CommandPaletteMixin(CommandRowsMixin, CommandCompletionsMixin):
    """Builds and drives the command palette."""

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
            Gtk.EntryIconPosition.PRIMARY, Icon.SEARCH)
        self.command_close_icon = Icon.CLOSE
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
        # The rows are picked, so the list lets one be chosen.
        self.command_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.command_list.add_css_class("command-list")

        # The list is as tall as it needs to be, up to a handful of rows,
        # and then it scrolls.
        list_scrolled = Gtk.ScrolledWindow()
        list_scrolled.set_child(self.command_list)
        list_scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        list_scrolled.set_propagate_natural_height(True)
        list_scrolled.set_max_content_height(320)
        panel.append(list_scrolled)

        self.command_note = Gtk.Label(label="")
        self.command_note.set_xalign(0.0)
        self.command_note.add_css_class("command-note")
        panel.append(self.command_note)

        return panel

    # -- opening and closing ------------------------------------------------- #
    def open_command_palette(self, text=""):
        """Show the palette with ``text`` written and the cursor in the field."""
        palette = getattr(self, "command_palette", None)
        if palette is None:
            return
        palette.set_visible(True)
        sheet = getattr(self, "command_sheet", None)
        if sheet is not None:
            sheet.set_visible(True)
        self.command_entry.set_text(str(text or ""))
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

    def on_command_sheet_clicked(self, _gesture, _n_press, x, y):
        """A click away from the palette closes it."""
        self.close_command_palette()

    # -- what is written ----------------------------------------------------- #
    def on_command_palette_search(self, entry):
        """Show what can be written at this point of the command line."""
        written = entry.get_text().strip()
        path, looking = self._command_path(written)
        entries = self._visible_entries(
            self._command_entries(path, written_text=entry.get_text(),
                                  looking=looking),
            looking)

        while child := self.command_list.get_first_child():
            self.command_list.remove(child)

        # A line that can be run is offered first.
        runnable = self._command_that_can_run(written)
        if runnable is not None:
            self.command_list.append(self._build_run_row(written))

        visible, total = self._limited_entries(entries)
        shown = 0
        for label, detail, insert in visible:
            self.command_list.append(self._build_entry_row(label, detail, insert))
            shown += 1

        if total > shown:
            self.command_note.set_visible(True)
            self.command_note.set_text(
                f"Showing {shown} of {total} matches. Type to narrow.")
        elif runnable is None and not shown:
            self.command_note.set_visible(True)
            if written:
                self.command_note.set_text(f"Nothing matches \"{written}\".")
            else:
                self.command_note.set_text(
                    "Write a command, or pick one from the list.")
        else:
            self.command_note.set_visible(False)
        return False

    def on_command_palette_activate(self, entry):
        """Run what has been written."""
        written = entry.get_text().strip()
        if not written:
            return
        if self.run_command(written):
            self.close_command_palette()

    def on_command_palette_key_pressed(self, controller, keyval, _keycode, state):
        """Escape leaves the palette."""
        if keyval == Gdk.KEY_Escape:
            self.close_command_palette()
            return True
        return False

    # -- carrying a command out ---------------------------------------------- #
    def run_command(self, text, _resolution_confirmed=False):
        """Carry out a command line.

        Returns True when the command was carried out.
        """
        if not _resolution_confirmed:
            from isoxya.ui.shell.project_resolution_warning import (
                command_project_resolution_change,
                confirm_project_resolution_change,
            )

            change = command_project_resolution_change(self, text)
            if change is not None:
                old, new = change
                if confirm_project_resolution_change(
                        self, old, new,
                        lambda: self.run_command(
                            text, _resolution_confirmed=True),
                        parent=self):
                    return True
        try:
            outcome = carry_out(command_target(self), text)
        except CommandError as exc:
            self.command_failed(str(exc))
            return False

        message = (outcome.message
                   if isinstance(outcome, CommandOutcome) else outcome)
        if message:
            self.command_said(message)
        if (isinstance(outcome, CommandOutcome)
                and outcome.run_request is not None):
            starter = getattr(self, "start_run_request", None)
            if callable(starter):
                return bool(starter(outcome.run_request))
        return True

    # -- what a command shows ------------------------------------------------ #
    def command_changed(self, variables=False):
        """Show what has changed on the screen and write it down."""
        if getattr(self, "_command_batch_depth", 0):
            self._command_batch_changed = True
            if variables:
                self._command_batch_variables = True
            return
        self._apply_command_changed(variables)

    def begin_command_batch(self):
        """Defer command-changed work until the matching end call."""
        depth = getattr(self, "_command_batch_depth", 0)
        if depth == 0:
            self._command_batch_changed = False
            self._command_batch_variables = False
            # The first command in the batch captures the pre-batch undo
            # state; the rest of the batch reuses it.
            self._command_batch_undo_pushed = False
        self._command_batch_depth = depth + 1

    def end_command_batch(self):
        """Apply one rebuild and save for everything in the batch."""
        depth = getattr(self, "_command_batch_depth", 0)
        if depth <= 0:
            return
        depth -= 1
        self._command_batch_depth = depth
        if depth == 0:
            self._command_batch_undo_pushed = False
        if depth == 0 and getattr(self, "_command_batch_changed", False):
            variables = bool(getattr(self, "_command_batch_variables", False))
            self._command_batch_changed = False
            self._command_batch_variables = False
            self._apply_command_changed(variables)

    def _apply_command_changed(self, variables=False):
        refresh = getattr(self, "refresh_action_tree", None)
        if callable(refresh):
            refresh()
        else:
            self.rebuild_list_box()
        detached = getattr(self, "refresh_detached_actions", None)
        if callable(detached):
            detached()
        # A command may have made, renamed or removed a subflow.
        invalidate = getattr(self, "invalidate_subflow_panel", None)
        if callable(invalidate):
            invalidate()
        # The workflow is what the command was about.  When the last action
        # is gone, show its empty page instead of leaving a blank list.
        page = "list" if self.actions else "empty"
        if self.main_stack.get_visible_child_name() != page:
            self.main_stack.set_visible_child_name(page)
        if variables:
            self.rebuild_var_list(animate=True)
            self.runtime_variables = copy.deepcopy(self.variables)
        request_save = getattr(self, "request_save", None)
        if callable(request_save):
            request_save("command")
        else:
            self.save_app_state()

    def command_said(self, message):
        """Announce a result that the editor cannot show on its own."""
        text = str(message or "")
        if "clipboard" not in text.lower():
            return
        self.toast_overlay.add_toast(Adw.Toast.new(text))

    def command_failed(self, message):
        """Tell the user that the command could not be carried out."""
        report_status_error(self, message)
        self.command_note.set_visible(True)
        self.command_note.set_text(message)
        toast = Adw.Toast.new(message)
        self.toast_overlay.add_toast(toast)

    def _focus_command_entry(self):
        """Put the cursor in the field of the palette."""
        entry = getattr(self, "command_entry", None)
        if entry is not None and entry.get_mapped():
            # Plain grab_focus() selects the whole line, which would make
            # the next keystroke replace the command instead of adding to it.
            entry.grab_focus_without_selecting()
        return False
