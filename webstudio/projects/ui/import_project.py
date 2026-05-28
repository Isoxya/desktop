# -*- coding: utf-8 -*-
"""Choose an external project file and copy it into the project library."""

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from webstudio.browser.ui.profile_prompt import prompt_bundle_extras
from webstudio.project.bundle import bundle_extras
from webstudio.project.chat_archive import project_has_chat
from webstudio.projects import library as project_library
from webstudio.projects.ui.confirm_replace import confirm_replace
from webstudio.ui.dialog_helpers import _run_bg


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
        has_chat = project_has_chat(source)
        if not subflows and profile is None and not has_chat:
            self._write(source, destination, _empty_choice())
            return

        def on_choice(choice):
            if choice is not None:
                self._write(source, destination, choice)

        prompt_bundle_extras(
            self.dialog_parent, profile, subflows, on_choice,
            has_chat=has_chat)

    def _write(self, source, destination, choice):
        self._show_progress()
        _run_bg(
            lambda: project_library.import_project(
                source, destination,
                install_subflows=choice["install_subflows"],
                install_profile=choice["install_profile"],
                profile_name=choice["profile_name"],
                profile_token=choice["profile_token"],
                include_chat=choice.get("include_chat", True)),
            self._write_finished,
            self._write_failed)

    def _show_progress(self):
        self._progress = Adw.Window(
            transient_for=self.dialog_parent, modal=True)
        self._progress.set_default_size(340, 150)
        self._progress.set_title("Importing Project")
        self._progress.set_destroy_with_parent(True)
        self._progress.connect("close-request", lambda _window: True)
        toolbar = Adw.ToolbarView()
        self._progress.set_content(toolbar)
        toolbar.add_top_bar(Adw.HeaderBar())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)
        self._progress_spinner = Gtk.Spinner()
        self._progress_spinner.set_size_request(32, 32)
        self._progress_spinner.start()
        box.append(self._progress_spinner)
        box.append(Gtk.Label(label="Copying project and extras…"))
        toolbar.set_content(box)
        self._progress.present()

    def _close_progress(self):
        spinner = getattr(self, "_progress_spinner", None)
        if spinner is not None:
            spinner.stop()
            self._progress_spinner = None
        progress = getattr(self, "_progress", None)
        if progress is not None:
            progress.destroy()
            self._progress = None

    def _write_finished(self, destination):
        self._close_progress()
        self.on_done(destination, False)

    def _write_failed(self, exc):
        self._close_progress()
        self.on_error("Import Failed", f"Could not import:\n\n{exc}")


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
        "include_chat": True,
    }
