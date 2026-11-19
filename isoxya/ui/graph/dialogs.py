# -*- coding: utf-8 -*-
"""Small questions the Graph view asks: a name, or a yes."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk


def ask_text(parent, heading, body, initial, confirm, on_confirm):
    """Ask for one line of text; ``on_confirm(text)`` runs on Confirm."""
    dialog = Adw.MessageDialog(
        transient_for=parent.get_root(), heading=heading, body=body)
    entry = Gtk.Entry()
    entry.set_text(initial or "")
    entry.set_activates_default(True)
    entry.set_width_chars(32)
    dialog.set_extra_child(entry)
    dialog.add_response("cancel", "Cancel")
    dialog.add_response("ok", confirm)
    dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("ok")
    dialog.set_close_response("cancel")

    def answered(_dialog, response):
        if response == "ok":
            on_confirm(entry.get_text())

    dialog.connect("response", answered)
    dialog.present()
    entry.grab_focus()
    entry.select_region(0, -1)
    return dialog


def ask_yes(parent, heading, body, confirm, on_confirm):
    """Ask before doing something that is hard to take back."""
    dialog = Adw.MessageDialog(
        transient_for=parent.get_root(), heading=heading, body=body)
    dialog.add_response("cancel", "Cancel")
    dialog.add_response("ok", confirm)
    dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("ok")
    dialog.set_close_response("cancel")
    dialog.connect(
        "response", lambda _d, response: on_confirm()
        if response == "ok" else None)
    dialog.present()
    return dialog
