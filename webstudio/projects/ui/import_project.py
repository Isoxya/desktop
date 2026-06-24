# -*- coding: utf-8 -*-
"""Choose an external project file and copy it into the project library."""

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw

from webstudio.browser.ui.profile_prompt import prompt_bundle_extras
from webstudio.project.bundle import bundle_extras
from webstudio.projects import library as project_library
from webstudio.projects.ui.confirm_replace import confirm_replace


class ProjectImporter:
    """Copy a chosen project file into the project library."""

    def __init__(self, parent_window, dialog_parent, on_done, on_error):
        self.parent_window = parent_window
        self.dialog_parent = dialog_parent
        self.on_done = on_done
        self.on_error = on_error

    def start_with_path(self, path):
        """Import a file that another dialog already chose."""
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


def open_or_import_project(parent_window, dialog_parent, path,
                           on_open, on_error):
    """Open a chosen file in place or copy it into the project library."""
    active = getattr(parent_window, "state_file_path", None)
    library_dir = os.path.abspath(project_library.projects_dir())
    in_library = os.path.dirname(os.path.abspath(path)) == library_dir
    if in_library or (active and os.path.abspath(path) == os.path.abspath(active)):
        on_open(path)
        return

    dialog = Adw.MessageDialog(
        transient_for=dialog_parent,
        heading="Open or Import?",
        body=(f"'{project_library.project_name(path)}' is outside your "
              "project library."),
    )
    dialog.add_response("cancel", "Cancel")
    dialog.add_response("open", "Open in Place")
    dialog.add_response("import", "Import into Library")
    dialog.set_response_appearance("import", Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("open")
    dialog.set_close_response("cancel")

    def on_response(_dialog, response):
        if response == "open":
            on_open(path)
        elif response == "import":
            ProjectImporter(
                parent_window, dialog_parent,
                on_done=lambda destination, _already: on_open(destination),
                on_error=on_error).start_with_path(path)

    dialog.connect("response", on_response)
    dialog.present()


def _empty_choice():
    return {
        "install_profile": False,
        "install_subflows": False,
        "profile_name": None,
        "profile_token": None,
    }
