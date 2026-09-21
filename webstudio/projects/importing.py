# -*- coding: utf-8 -*-
"""Headless orchestration for project and subflow imports.

The GTK windows stay thin: they supply toasts, dialogs and a background
runner, while this module decides what to validate, ask and copy.  Keeping the
flow here means import failures are testable without a display, and every
failure path reports through the same callbacks.
"""

from webstudio.project.bundle import bundle_extras
from webstudio.project.chat_archive import project_has_chat
from webstudio.project.subflows import import_subflow_file
from webstudio.projects import library as project_library


CORRUPT_PROJECT_TOAST = "Could not import this file as a project."
CORRUPT_SUBFLOW_TOAST = "Could not import this file as a subflow."


def _run_inline(worker, on_ok, on_err):
    """Fallback background runner used where no GLib loop exists."""
    try:
        result = worker()
    except Exception as exc:  # pragma: no cover - exercised through fakes
        on_err(exc)
        return
    on_ok(result)


def _empty_choice():
    return {
        "install_profile": False,
        "install_subflows": False,
        "profile_name": None,
        "profile_token": None,
        "include_chat": True,
    }


class ProjectImporter:
    """Copy a chosen project file into the project library.

    ``toast`` receives one short, user-facing sentence.  ``on_error`` receives
    the detailed heading and body for the error dialog.  Both are callables so
    the class itself needs no GTK.
    """

    def __init__(self, parent_window, dialog_parent, on_done, on_error, *,
                 toast=None, confirm=None, prompt_extras=None,
                 run_background=None, show_progress=None,
                 close_progress=None, copy_project=None,
                 library_dir=None, active_path=None):
        self.parent_window = parent_window
        self.dialog_parent = dialog_parent
        self.on_done = on_done
        self.on_error = on_error
        self.toast = toast or (lambda _message: None)
        self.confirm = confirm
        self.prompt_extras = prompt_extras
        self.run_background = run_background or _run_inline
        self.show_progress = show_progress or (lambda: None)
        self.close_progress = close_progress or (lambda: None)
        self.copy_project = copy_project or project_library.import_project
        self.library_dir = library_dir
        self.active_path = active_path

    # -- public ----------------------------------------------------------- #

    def start_with_path(self, path):
        """Import a file that another dialog already chose."""
        self._copy(path)

    # -- steps ------------------------------------------------------------ #

    def _fail(self, exc, heading="Import Failed",
              message=CORRUPT_PROJECT_TOAST):
        self.toast(message)
        self.on_error(heading, f"Could not import:\n\n{exc}")

    def _copy(self, source):
        try:
            project_library.validate_project_file(source)
        except ValueError as exc:
            self._fail(exc)
            return

        try:
            name = project_library.project_name(source)
            destination = project_library.project_path(
                name, self.library_dir)
        except ValueError as exc:
            self._fail(exc)
            return

        import os

        if os.path.abspath(source) == os.path.abspath(destination):
            self.on_done(destination, True)
            return
        active = self.active_path
        if active and os.path.abspath(destination) == os.path.abspath(active):
            self.on_error(
                "Project Is Open",
                "That project is currently open. Switch to another project "
                "before importing over it.")
            return

        def proceed():
            self._ask_extras(source, destination)

        if self.confirm is None:
            proceed()
        else:
            self.confirm(
                destination, proceed,
                f"'{name}' already exists in the project library.\n\n"
                "Replacing it will permanently overwrite that project file.")

    def _ask_extras(self, source, destination):
        try:
            subflows, profile = bundle_extras(source)
            has_chat = project_has_chat(source)
        except Exception as exc:
            self._fail(exc)
            return
        if not subflows and profile is None and not has_chat:
            self._write(source, destination, _empty_choice())
            return
        if self.prompt_extras is None:
            self._write(source, destination, _empty_choice())
            return

        def on_choice(choice):
            if choice is not None:
                self._write(source, destination, choice)

        self.prompt_extras(
            self.dialog_parent, profile, subflows, on_choice,
            has_chat=has_chat)

    def _write(self, source, destination, choice):
        self.show_progress()
        self.run_background(
            lambda: self.copy_project(
                source, destination,
                install_subflows=choice["install_subflows"],
                install_profile=choice["install_profile"],
                profile_name=choice["profile_name"],
                profile_token=choice["profile_token"],
                include_chat=choice.get("include_chat", True)),
            self._write_finished,
            self._write_failed)

    def _write_finished(self, destination):
        self.close_progress()
        self.on_done(destination, False)

    def _write_failed(self, exc):
        self.close_progress()
        self._fail(exc)


class SubflowImporter:
    """Add a project file to the application-level subflow library."""

    def __init__(self, *, toast, on_error, on_imported, prompt_extras=None,
                 import_file=None, load_extras=None):
        self.toast = toast
        self.on_error = on_error
        self.on_imported = on_imported
        self.prompt_extras = prompt_extras
        self.import_file = import_file or import_subflow_file
        self.load_extras = load_extras or bundle_extras

    def _fail(self, exc, heading="Could Not Import Subflow"):
        self.toast(CORRUPT_SUBFLOW_TOAST)
        self.on_error(
            heading,
            f"The file could not be read as a WebStudio project:\n\n{exc}")

    def start(self, path):
        try:
            project_library.validate_project_file(path)
        except ValueError as exc:
            self._fail(exc)
            return
        try:
            subflows, profile = self.load_extras(path)
        except Exception as exc:
            self._fail(exc)
            return
        if not subflows and profile is None:
            self._import(path)
            return
        if self.prompt_extras is None:
            self._import(path)
            return

        def on_choice(choice):
            if choice is None:
                return
            self._import(
                path,
                install_embedded_profile=choice["install_profile"],
                install_embedded_subflows=choice["install_subflows"],
                profile_name=choice["profile_name"],
                profile_token=choice["profile_token"])

        self.prompt_extras(profile, subflows, on_choice)

    def _import(self, path, install_embedded_profile=True,
                install_embedded_subflows=True, profile_name=None,
                profile_token=None):
        try:
            subflow = self.import_file(
                path,
                install_embedded_profile=install_embedded_profile,
                install_embedded_subflows=install_embedded_subflows,
                profile_name=profile_name,
                profile_token=profile_token)
        except Exception as exc:
            self._fail(
                exc, heading="Could Not Import Subflow")
            return
        self.on_imported(subflow)
