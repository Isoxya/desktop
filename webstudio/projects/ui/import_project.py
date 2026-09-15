# -*- coding: utf-8 -*-
"""Choose an external project file and copy it into the project library."""

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from webstudio.browser.ui.profile_prompt import prompt_bundle_extras
from webstudio.projects import library as project_library
from webstudio.projects.importing import (
    ProjectImporter as _HeadlessProjectImporter,
)
from webstudio.projects.ui.confirm_replace import confirm_replace
from webstudio.ui.dialog_helpers import _run_bg


class ProjectImporter(_HeadlessProjectImporter):
    """Copy a chosen project file into the project library.

    The decision making lives in :mod:`webstudio.projects.importing`; this
    subclass supplies the GTK dialogs, toasts and progress window.
    """

    def __init__(self, parent_window, dialog_parent, on_done, on_error):
        self.parent_window = parent_window
        self.dialog_parent = dialog_parent
        super().__init__(
            parent_window,
            dialog_parent,
            on_done,
            on_error,
            toast=self._toast,
            confirm=self._confirm,
            prompt_extras=prompt_bundle_extras,
            run_background=self._run_background,
            show_progress=self._show_progress,
            close_progress=self._close_progress,
            active_path=getattr(parent_window, "state_file_path", None),
        )

    def _run_background(self, worker, on_ok, on_err):
        """Copy the archive and extras without blocking the UI thread."""
        return _run_bg(worker, on_ok, on_err)

    def _toast(self, message):
        overlay = getattr(self.parent_window, "toast_overlay", None)
        if overlay is not None:
            overlay.add_toast(Adw.Toast.new(message))

    def _confirm(self, destination, proceed, message):
        confirm_replace(
            self.parent_window, destination, proceed, message,
            transient_for=self.dialog_parent, on_error=self.on_error)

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
