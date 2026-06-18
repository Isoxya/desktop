# -*- coding: utf-8 -*-
"""Prompts for browser profiles carried inside a project bundle."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from webstudio.browser import profiles


def prompt_embedded_profile(parent, profile, on_choice):
    """Ask whether to install a bundle's profile or use an installed one.

    ``on_choice(action, name, token)`` receives one of ``install``, ``use`` or
    ``cancel``.  For ``use``, ``name`` and ``token`` identify the selected
    library profile.
    """
    name = str(profile.get("name") or profiles.DEFAULT_PROFILE)
    token = profile.get("token")
    browser = profiles.token_to_label(token) if token else "browser"

    dialog = Adw.MessageDialog(
        transient_for=parent,
        heading="Install Embedded Browser Profile?",
        body=(f"This project includes the {browser} profile '{name}'.\n\n"
              "Install it in the Profile Manager, or choose a profile that "
              "is already installed?"),
    )
    dialog.add_response("cancel", "Cancel")
    dialog.add_response("choose", "Use Installed Profile…")
    dialog.add_response("install", "Install Profile")
    dialog.set_response_appearance(
        "install", Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("install")
    dialog.set_close_response("cancel")

    def on_response(dlg, response_id):
        if response_id == "install":
            on_choice("install", name, token)
        elif response_id == "choose":
            choose_installed_profile(
                parent, token,
                lambda record: on_choice(
                    "use", record["name"], record["token"])
                if record else on_choice("cancel", None, None))
        else:
            on_choice("cancel", None, None)

    dialog.connect("response", on_response)
    dialog.present()
    return dialog


def choose_installed_profile(parent, token, on_selected):
    """Let the user pick a profile from the profile library.

    ``on_selected(record)`` is called with the chosen profile record, or
    ``None`` when the picker is cancelled or no profile is available.
    """
    records = profiles.list_library_profiles(token)
    if not records:
        _show_no_profiles(parent, token, on_selected)
        return None

    if token is None:
        labels = [f"{item['name']} ({profiles.token_to_label(item['token'])})"
                  for item in records]
    else:
        labels = [item["name"] for item in records]

    dialog = Adw.Window(transient_for=parent, modal=True)
    dialog.set_default_size(420, 220)
    dialog.set_title("Choose a Browser Profile")
    toolbar = Adw.ToolbarView()
    dialog.set_content(toolbar)
    toolbar.add_top_bar(Adw.HeaderBar())

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
    box.set_margin_top(20)
    box.set_margin_bottom(20)
    box.set_margin_start(20)
    box.set_margin_end(20)

    label = Gtk.Label(
        label="Choose an installed browser profile for this project.")
    label.set_xalign(0.0)
    label.set_wrap(True)
    box.append(label)

    dropdown = Gtk.DropDown.new_from_strings(labels)
    dropdown.set_hexpand(True)
    box.append(dropdown)

    buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    buttons.set_halign(Gtk.Align.END)
    cancel = Gtk.Button(label="Cancel")
    use = Gtk.Button(label="Use Profile")
    use.add_css_class("suggested-action")
    buttons.append(cancel)
    buttons.append(use)
    box.append(buttons)
    toolbar.set_content(box)
    dialog.set_default_widget(use)

    finished = False

    def finish(record):
        nonlocal finished
        if finished:
            return
        finished = True
        on_selected(record)

    def on_cancel(_button):
        finish(None)
        dialog.close()

    def on_use(_button):
        index = dropdown.get_selected()
        if not (0 <= index < len(records)):
            return
        finish(records[index])
        dialog.close()

    def on_close(_dialog):
        finish(None)
        return False

    cancel.connect("clicked", on_cancel)
    use.connect("clicked", on_use)
    dialog.connect("close-request", on_close)
    dialog.present()
    return dialog


def _show_no_profiles(parent, token, on_selected):
    browser = profiles.token_to_label(token) if token else "this browser"
    dialog = Adw.MessageDialog(
        transient_for=parent,
        heading="No Installed Profiles",
        body=(f"There are no installed profiles for {browser}.\n\n"
              "Install the embedded profile, or add a profile in "
              "Settings → Profile Manager first."),
    )
    dialog.add_response("ok", "OK")
    dialog.set_default_response("ok")
    dialog.set_close_response("ok")
    dialog.connect("response", lambda _dlg, _response: on_selected(None))
    dialog.present()
    return dialog
