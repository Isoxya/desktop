# -*- coding: utf-8 -*-
"""Shared widgets for the bottom consoles and their compact log rows."""

from gi.repository import GLib, Gtk, Pango


class BottomConsoleRow(Gtk.ListBoxRow):
    """One compact row shared by command history and the browser log."""

    def __init__(self, entry):
        super().__init__()
        self.set_activatable(False)
        self.set_selectable(False)
        self.add_css_class("command-history-row")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        box.add_css_class("command-history-content")

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        stamp = Gtk.Label(label=f"[{entry.get('time') or '--:--:--'}]")
        stamp.set_valign(Gtk.Align.START)
        stamp.add_css_class("command-history-time")
        top.append(stamp)

        text = str(entry.get("text") or "")
        command = Gtk.Label(label=text)
        command.set_xalign(0)
        command.set_hexpand(True)
        command.set_ellipsize(Pango.EllipsizeMode.END)
        command.add_css_class("command-history-text")
        command.set_tooltip_text(text)
        top.append(command)
        box.append(top)

        message = str(entry.get("message") or "")
        if message:
            note = Gtk.Label(label=f"→ {message}")
            note.set_xalign(0)
            note.set_ellipsize(Pango.EllipsizeMode.END)
            note.add_css_class("command-history-message")
            note.set_tooltip_text(message)
            box.append(note)

        self.set_child(box)


class BottomConsole:
    """The shared panel chrome and widgets for a bottom console."""

    def __init__(
            self, *, title, empty_status, panel_class, title_class,
            status_class, list_class, scroll_class, height,
            list_top_margin=6):
        self.list_box = Gtk.ListBox()
        self.list_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self.list_box.add_css_class("boxed-list")
        self.list_box.add_css_class(list_class)
        self.list_box.set_margin_start(12)
        self.list_box.set_margin_end(12)
        self.list_box.set_margin_top(list_top_margin)
        self.list_box.set_margin_bottom(6)

        self.scrolled = Gtk.ScrolledWindow()
        self.scrolled.set_child(self.list_box)
        self.scrolled.set_size_request(-1, height)
        self.scrolled.set_policy(
            Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scrolled.add_css_class(scroll_class)

        self.panel = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.panel.add_css_class(panel_class)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.set_margin_top(6)
        header.set_margin_start(12)
        header.set_margin_end(12)
        self.title_label = Gtk.Label(label=title)
        self.title_label.add_css_class(title_class)
        self.title_label.set_halign(Gtk.Align.START)
        header.append(self.title_label)
        self.status_label = Gtk.Label(label=empty_status)
        self.status_label.add_css_class(status_class)
        self.status_label.add_css_class("dim-label")
        self.status_label.set_halign(Gtk.Align.END)
        self.status_label.set_hexpand(True)
        header.append(self.status_label)
        self.panel.append(header)
        self.panel.append(self.scrolled)

        self.revealer = Gtk.Revealer()
        self.revealer.set_transition_type(
            Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.revealer.set_transition_duration(250)
        self.revealer.set_reveal_child(False)
        self.revealer.set_child(self.panel)


def build_bottom_console(**kwargs):
    """Build one bottom console with the shared widget structure."""
    return BottomConsole(**kwargs)


def scroll_console_to_bottom(scrolled):
    """Keep the newest row in view after the next layout pass."""
    if scrolled is None:
        return

    def scroll():
        adjustment = scrolled.get_vadjustment()
        if adjustment is not None:
            adjustment.set_value(max(
                0.0,
                adjustment.get_upper() - adjustment.get_page_size()))
        return False

    GLib.idle_add(scroll)
