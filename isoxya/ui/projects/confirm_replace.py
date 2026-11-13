# -*- coding: utf-8 -*-
"""Ask before replacing a project file, keeping a backup copy."""

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw

from isoxya.projects.core import backup_state_file


def confirm_replace(parent_window, path, on_replace, body,
                    transient_for=None, on_error=None):
    """Run ``on_replace`` after the user confirms overwriting ``path``."""
    if not os.path.exists(path):
        on_replace()
        return None

    dialog = Adw.MessageDialog(
        transient_for=transient_for,
        heading="Replace Existing File?",
        body=body,
    )
    dialog.add_response("cancel", "Cancel")
    dialog.add_response("replace", "Replace")
    dialog.set_response_appearance(
        "replace", Adw.ResponseAppearance.DESTRUCTIVE)
    dialog.set_default_response("cancel")
    dialog.set_close_response("cancel")

    def on_response(_dialog, response_id):
        if response_id != "replace":
            return
        try:
            backup = backup_state_file(path, reason="before-replace")
        except Exception as exc:
            if callable(on_error):
                on_error(
                    "Could Not Back Up Existing File",
                    "The existing file was not replaced because a backup "
                    f"could not be made:\n\n{exc}",
                    transient_for=transient_for,
                )
            return
        if backup:
            parent_window.toast_overlay.add_toast(
                Adw.Toast.new(f"Backup saved: {os.path.basename(backup)}"))
        on_replace()

    dialog.connect("response", on_response)
    dialog.present()
    return dialog
