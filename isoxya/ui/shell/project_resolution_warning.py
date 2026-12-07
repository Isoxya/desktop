# -*- coding: utf-8 -*-
"""Warn before changing a project resolution used by coordinate actions.

Coordinate actions store pixel positions measured at the project's resolution.
When the project contains any action from the hard browser group, changing
that resolution can silently make the recorded positions miss their targets.
"""

from isoxya.command_engine.language import parse_command, split_arguments
from isoxya.settings.project_resolution import (
    parse_project_resolution, project_resolution, resolution_label,
)
from isoxya.ui.shell.run_viewport_warning import all_hard_action_names


def project_hard_action_names(host):
    """Hard-action names anywhere in the project, including every subflow."""
    if host is None:
        return ()
    sync = getattr(host, "sync_active_local", None)
    if callable(sync):
        try:
            sync()
        except Exception:
            pass
    action_lists = []
    main_document = getattr(host, "main_document", None)
    if callable(main_document):
        try:
            main = main_document() or {}
        except Exception:
            main = {}
        action_lists.append(main.get("actions") or [])
    else:
        action_lists.append(getattr(host, "actions", None) or [])
    records = getattr(host, "local_subflows", None) or []
    for record in records:
        if isinstance(record, dict):
            action_lists.append(record.get("actions") or [])
    return all_hard_action_names(action_lists, records)


def resolution_label_for(value):
    """A display label for a ``(width, height)`` pair or label."""
    if isinstance(value, (tuple, list)) and len(value) == 2:
        return resolution_label(value[0], value[1])
    return str(value or "")


def command_project_resolution_change(host, text):
    """``(old, new)`` dimensions when ``text`` changes the resolution."""
    try:
        command, tail = parse_command(text)
    except Exception:
        return None
    if str((command or {}).get("id") or "") != "settings/set":
        return None
    arguments = split_arguments(tail)
    if any(isinstance(item, str) for item in arguments):
        return None
    values = {
        item[0]: item[1] for item in arguments
        if isinstance(item, tuple) and len(item) == 2
    }
    if "project_resolution" not in values:
        return None
    new = parse_project_resolution(values["project_resolution"])
    if new is None:
        return None
    old = project_resolution(getattr(host, "webdriver_config", None))
    if new == old:
        return None
    return old, new


def present_project_resolution_warning(
        parent, old, new, names, on_confirm, on_cancel=None):
    """Ask whether to change the resolution while hard actions exist."""
    from gi.repository import Adw

    old_label = resolution_label_for(old)
    new_label = resolution_label_for(new)
    listed = "\n".join(f"• {name}" for name in names)
    body = (
        "This project contains browser actions from the hard actions "
        f"group:\n\n{listed}\n\n"
        f"Those actions use coordinates recorded for the {old_label} project "
        f"resolution. Changing it to {new_label} may make them click, hover, "
        "or drag in the wrong place.")
    dialog = Adw.MessageDialog(
        transient_for=parent,
        modal=True,
        heading="Change Project Resolution?",
        body=body,
    )
    dialog.add_response("cancel", "Cancel")
    dialog.add_response("change", "Change Resolution")
    dialog.set_response_appearance(
        "change", Adw.ResponseAppearance.DESTRUCTIVE)
    dialog.set_default_response("cancel")
    dialog.set_close_response("cancel")

    def on_response(_dialog, response):
        dialog.destroy()
        if response == "change":
            on_confirm()
        elif callable(on_cancel):
            on_cancel()

    dialog.connect("response", on_response)
    dialog.present()
    return dialog


def confirm_project_resolution_change(
        host, old, new, on_confirm, on_cancel=None, parent=None):
    """Show the warning when needed; True means the change was intercepted."""
    if host is None:
        return False
    if getattr(host, "_resolution_warning_open", False):
        return True
    names = project_hard_action_names(host)
    if not names:
        return False
    host._resolution_warning_open = True

    def finish(confirmed):
        host._resolution_warning_open = False
        if confirmed:
            on_confirm()
        elif callable(on_cancel):
            on_cancel()

    present_project_resolution_warning(
        parent or host, old, new, names,
        lambda: finish(True), lambda: finish(False))
    return True


__all__ = [
    "command_project_resolution_change",
    "confirm_project_resolution_change", "present_project_resolution_warning",
    "project_hard_action_names", "resolution_label_for",
]
