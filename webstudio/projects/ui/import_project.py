# -*- coding: utf-8 -*-
"""Choose an external project file and copy it into the project library."""

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gio, Gtk

from webstudio.browser.ui.profile_prompt import prompt_bundle_extras
from webstudio.project.bundle import bundle_extras
from webstudio.projects import library as project_library
from webstudio.projects.ui.confirm_replace import confirm_replace


class ProjectImporter:
    """Ask for a project file, then copy it into the project library."""

    def __init__(self, parent_window, dialog_parent, on_done, on_error):
        self.parent_window = parent_window
        self.dialog_parent = dialog_parent
        self.on_done = on_done
        self.on_error = on_error

    def start(self):
        dialog = Gtk.FileDialog.new()
        dialog.set_title("Import WebStudio Project")
        file_filter = Gtk.FileFilter()
        file_filter.set_name("WebStudio Project Archives (*.webstudio)")
        file_filter.add_pattern("*.webstudio")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(file_filter)
        dialog.set_filters(filters)
        dialog.set_default_filter(file_filter)
        dialog.open(self.dialog_parent, None, self._on_file)

    def _on_file(self, dialog, result):
        try:
            file = dialog.open_finish(result)
        except Exception:
            return
        path = file.get_path() if file is not None else None
        if path:
            self._copy(path)

    def _copy(self, source):
        name = project_library.project_name(source)
        destination = project_library.project_path(name)
        if os.path.abspath(source) == os.path.abspath(destination):
            self.on_done(destination, True)
            return
        active = getattr(self.parent_window, "state_file_path", None)
        if active and os.path.abspath(destination) == os.path.abspath(active):
            self.on_error(
                "Project Is Open",
                "That project is currently open. Switch to another project "
                "before importing over it.")
            return

        confirm_replace(
            self.parent_window, destination,
            lambda: self._ask_extras(source, destination),
            f"'{name}' already exists in the project library.\n\n"
            "Replacing it will permanently overwrite that project file.",
            transient_for=self.dialog_parent, on_error=self.on_error)

    def _ask_extras(self, source, destination):
        subflows, profile = bundle_extras(source)
        if not subflows and profile is None:
            self._write(source, destination, _empty_choice())
            return

        def on_choice(choice):
            if choice is not None:
                self._write(source, destination, choice)

        prompt_bundle_extras(
            self.dialog_parent, profile, subflows, on_choice)

    def _write(self, source, destination, choice):
        try:
            project_library.import_project(
                source, destination,
                install_subflows=choice["install_subflows"],
                install_profile=choice["install_profile"],
                profile_name=choice["profile_name"],
                profile_token=choice["profile_token"])
        except Exception as exc:
            self.on_error("Import Failed", f"Could not import:\n\n{exc}")
            return
        self.on_done(destination, False)


def _empty_choice():
    return {
        "install_profile": False,
        "install_subflows": False,
        "profile_name": None,
        "profile_token": None,
    }
