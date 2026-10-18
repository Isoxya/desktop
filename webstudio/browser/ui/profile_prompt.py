# -*- coding: utf-8 -*-
"""Prompts for subflow projects and browser profiles carried in a bundle."""

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from webstudio.ui.key_handling import close_on_escape
from webstudio.browser import profiles


def prompt_bundle_extras(parent, profile, subflows, on_choice,
                         has_chat=False):
    """Ask which embedded extras to install.

    ``subflows`` is a list of archive member names.  ``has_chat`` adds an
    option to keep the project's saved AI conversation.  ``on_choice`` receives
    ``None`` when cancelled, or a dictionary with ``install_profile``,
    ``install_subflows``, ``include_chat``, ``profile_name`` and
    ``profile_token``.
    """
    names = _subflow_names(subflows)
    if profile is None and not names and not has_chat:
        on_choice(None)
        return None

    profile_name = str((profile or {}).get("name") or profiles.DEFAULT_PROFILE)
    token = (profile or {}).get("token")
    browser = profiles.token_to_label(token) if token else "browser"

    dialog = Adw.Window(transient_for=parent, modal=True)

    close_on_escape(dialog)
    dialog.set_default_size(540, 400)
    dialog.set_title("Project Extras")
    toolbar = Adw.ToolbarView()
    dialog.set_content(toolbar)
    header = Adw.HeaderBar()
    header.set_title_widget(Adw.WindowTitle(
        title="Project Extras",
        subtitle="Choose what to install"))
    toolbar.add_top_bar(header)

    page = Adw.PreferencesPage()
    scroller = Gtk.ScrolledWindow()
    scroller.set_child(page)
    scroller.set_vexpand(True)
    toolbar.set_content(scroller)

    group = Adw.PreferencesGroup()
    group.set_title("Embedded Content")
    group.set_description(_intro_text(
        names, profile, browser, profile_name, has_chat))
    page.add(group)

    subflow_switch = None
    if names:
        title = ("Install 1 subflow project" if len(names) == 1
                 else f"Install {len(names)} subflow projects")
        subflow_switch = Adw.SwitchRow(
            title=title, subtitle=_names_summary(names))
        subflow_switch.add_prefix(Gtk.Image.new_from_icon_name(
            "view-list-symbolic"))
        subflow_switch.set_active(True)
        group.add(subflow_switch)

    chat_switch = None
    if has_chat:
        chat_switch = Adw.SwitchRow(
            title="Import AI chat",
            subtitle="Keep the project's saved AI conversation.")
        chat_switch.add_prefix(Gtk.Image.new_from_icon_name(
            "chat-message-new-symbolic"))
        chat_switch.set_active(True)
        group.add(chat_switch)

    profile_switch = None
    if profile is not None:
        profile_switch = Adw.SwitchRow(
            title=f"Install browser profile '{profile_name}'",
            subtitle=(f"{browser} profile, including cookies and site data. "
                      "Turn this off to choose an installed profile instead."))
        profile_switch.add_prefix(Gtk.Image.new_from_icon_name(
            "web-browser-symbolic"))
        profile_switch.set_active(True)
        group.add(profile_switch)

    action_bar = Gtk.ActionBar()
    cancel = Gtk.Button(label="Cancel")
    proceed = Gtk.Button(label="Continue")
    proceed.add_css_class("suggested-action")
    action_bar.pack_start(cancel)
    action_bar.pack_end(proceed)
    toolbar.add_bottom_bar(action_bar)
    dialog.set_default_widget(proceed)

    finished = False
    closing = False

    def finish(choice):
        nonlocal finished
        if finished:
            return
        finished = True
        on_choice(choice)

    def on_cancel(_button):
        if finished:
            return
        finish(None)
        dialog.close()

    def on_proceed(_button):
        nonlocal closing
        if finished:
            return
        install_subflows = bool(
            subflow_switch is not None and subflow_switch.get_active())
        include_chat = bool(
            chat_switch is None or chat_switch.get_active())
        if profile is not None and not (
                profile_switch is not None and profile_switch.get_active()):
            closing = True
            dialog.close()
            choose_installed_profile(
                parent, token,
                lambda record: finish(_choice(
                    install_subflows=install_subflows,
                    include_chat=include_chat,
                    profile_name=record["name"] if record else None,
                    profile_token=record["token"] if record else None,
                )) if record else finish(None))
            return
        finish(_choice(
            install_profile=profile is not None,
            install_subflows=install_subflows,
            include_chat=include_chat,
        ))
        dialog.close()

    def on_close(_dialog):
        if not closing:
            finish(None)
        return False

    cancel.connect("clicked", on_cancel)
    proceed.connect("clicked", on_proceed)
    dialog.connect("close-request", on_close)
    dialog.present()
    return dialog


def choose_installed_profile(parent, token, on_selected):
    """Let the user pick a profile from the profile library.

    ``on_selected(record)`` is called with the chosen profile record, or
    ``None`` when the picker is cancelled or no profile is available.
    """
    records = [record for record in profiles.list_library_profiles(token)
               if not profiles.is_incognito(record["name"])]
    if not records:
        _show_no_profiles(parent, token, on_selected)
        return None

    if token is None:
        labels = [f"{item['name']} ({profiles.token_to_label(item['token'])})"
                  for item in records]
    else:
        labels = [item["name"] for item in records]

    dialog = Adw.Window(transient_for=parent, modal=True)

    close_on_escape(dialog)
    dialog.set_default_size(480, 260)
    dialog.set_title("Choose a Browser Profile")
    toolbar = Adw.ToolbarView()
    dialog.set_content(toolbar)
    header = Adw.HeaderBar()
    header.set_title_widget(Adw.WindowTitle(
        title="Choose a Browser Profile",
        subtitle="Pick an installed profile for this project"))
    toolbar.add_top_bar(header)

    page = Adw.PreferencesPage()
    toolbar.set_content(page)
    group = Adw.PreferencesGroup()
    group.set_title("Installed Profile")
    group.set_description(
        "Choose an installed browser profile for this project.")
    page.add(group)

    dropdown = Adw.ComboRow(title="Profile")
    dropdown.set_model(Gtk.StringList.new(labels))
    dropdown.set_selected(0)
    group.add(dropdown)

    action_bar = Gtk.ActionBar()
    cancel = Gtk.Button(label="Cancel")
    use = Gtk.Button(label="Use Profile")
    use.add_css_class("suggested-action")
    action_bar.pack_start(cancel)
    action_bar.pack_end(use)
    toolbar.add_bottom_bar(action_bar)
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


def _choice(install_profile=False, install_subflows=False, include_chat=True,
            profile_name=None, profile_token=None):
    return {
        "install_profile": bool(install_profile),
        "install_subflows": bool(install_subflows),
        "include_chat": bool(include_chat),
        "profile_name": profile_name,
        "profile_token": profile_token,
    }


def _subflow_names(subflows):
    names = []
    for member in subflows or []:
        base = os.path.splitext(os.path.basename(str(member or "")))[0]
        if base:
            names.append(base)
    return names


def _names_summary(names):
    if len(names) <= 3:
        return ", ".join(names)
    return ", ".join(names[:3]) + f", and {len(names) - 3} more"


def _intro_text(names, profile, browser, profile_name, has_chat=False):
    included = []
    if names:
        label = f"{len(names)} embedded subflow project"
        included.append(label + ("s" if len(names) != 1 else ""))
    if profile is not None:
        included.append(f"the {browser} profile '{profile_name}'")
    if has_chat:
        included.append("the saved AI chat")
    if len(included) == 1:
        summary = included[0]
    else:
        summary = ", ".join(included[:-1]) + f" and {included[-1]}"
    return f"This bundle includes {summary}. Choose what to install."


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
