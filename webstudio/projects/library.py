# -*- coding: utf-8 -*-
"""Project-file library: paths, listing and safe file operations.

The UI manager and the command/session layer both need to know where projects
live and how a project file is copied, renamed or deleted.  Keeping that here
means the GTK dialog only deals with widgets, confirmations and toasts.
"""

import copy
import glob
import os

from webstudio.app.paths import app_data_dir
from webstudio.project.bundle import (
    bundle_members, bundle_profile, install_bundle_extras,
    set_project_profile,
)
from webstudio.project.chat_archive import rewrite_project_chat
from webstudio.project.naming import is_safe_project_name, strip_project_extension
from webstudio.project.persistence import load_app_state, save_app_state
from webstudio.settings.defaults import DEFAULT_PROJECT_CONFIG, DEFAULT_VARIABLES
from webstudio.utils.files import atomic_copy_file

PROJECT_EXTENSION = ".webstudio"
DEFAULT_PROJECTS_DIR = os.path.join(app_data_dir(), "projects")


def projects_dir(directory=None):
    """Directory that holds the saved project files (created on demand)."""
    path = os.path.expanduser(str(directory or DEFAULT_PROJECTS_DIR))
    os.makedirs(path, exist_ok=True)
    return path


def project_name(path):
    """Bare project name of a project path."""
    return strip_project_extension(os.path.basename(str(path or "")))


def project_matches(path, query):
    """Whether a project path matches a manager search query.

    Matching is case-insensitive and checks both the bare project name and the
    full path.  An empty query matches every project.
    """
    needle = str(query or "").strip().casefold()
    if not needle:
        return True
    text = str(path or "")
    return (needle in project_name(text).casefold()
            or needle in text.casefold())


def project_path(name, directory=None):
    """Full path for ``name`` in the project library."""
    name = strip_project_extension(str(name or "").strip())
    if not is_safe_project_name(name):
        raise ValueError("Use a single project name without path separators.")
    return os.path.join(projects_dir(directory), name + PROJECT_EXTENSION)


def list_projects(directory=None):
    """Existing project files, sorted by path."""
    root = projects_dir(directory)
    return sorted(glob.glob(os.path.join(root, "*" + PROJECT_EXTENSION)))


def validate_project_file(path):
    """Raise ``ValueError`` when ``path`` is not a readable project file.

    Checking before the background copy means a corrupt file is reported
    immediately instead of leaving an import that fails somewhere in the
    library.  A file that decodes as JSON but is not actually a WebStudio
    project (for example an unrelated ``.json`` document) is rejected here
    too: importing it would later open a blank editor.
    """
    path = os.path.abspath(os.path.expanduser(str(path or "")))
    if not os.path.isfile(path):
        raise ValueError("The selected file does not exist.")
    try:
        with open(path, "rb"):
            pass
    except OSError as exc:
        raise ValueError(f"The selected file cannot be read: {exc}") from exc

    try:
        load_app_state(path, DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG)
    except Exception as exc:
        raise ValueError(f"The project file cannot be read: {exc}") from exc
    return path


def export_project(source, destination):
    """Copy a project file to ``destination``, adding the extension if needed."""
    destination = str(destination or "")
    if not destination.lower().endswith(PROJECT_EXTENSION):
        destination += PROJECT_EXTENSION
    atomic_copy_file(source, destination)
    return destination


def import_project(source, destination, install_subflows=True,
                   install_profile=True, profile_name=None,
                   profile_token=None, include_chat=True):
    """Copy an external project into the library at ``destination``.

    A bundle's selected subflow projects and browser profile are installed
    into the application libraries as well, so the imported project keeps
    working.  When ``install_profile`` is false, ``profile_name`` replaces the
    bundle's profile reference instead.  ``include_chat`` controls whether the
    project's saved AI conversation is kept.
    """
    if not str(source or "").lower().endswith(PROJECT_EXTENSION):
        raise ValueError("Not a WebStudio project file.")
    atomic_copy_file(source, destination)
    subflows, profiles = bundle_members(source)
    if subflows or profiles:
        install_bundle_extras(
            source, project_path=destination,
            install_subflows=install_subflows,
            install_profile=install_profile)
        if profiles and not install_profile and profile_name:
            embedded = bundle_profile(source) or {}
            set_project_profile(
                destination, profile_name, profile_token,
                replace_profile=embedded.get("name"))
    rewrite_project_chat(destination, include_chat=include_chat)
    return destination


def rename_project(source, new_name, directory=None):
    """Rename a project in place and return its new path."""
    new_name = strip_project_extension(str(new_name or "").strip())
    if not is_safe_project_name(new_name):
        raise ValueError("Use a single project name without path separators.")
    destination = os.path.join(
        os.path.dirname(os.path.abspath(source)), new_name + PROJECT_EXTENSION)
    os.replace(source, destination)
    return destination


def delete_project(path):
    """Delete a project file."""
    os.remove(path)


def create_project(path, variables, webdriver_config=None):
    """Write a new empty project; returns ``True`` on success.

    A new project that is not given an explicit project config starts from
    the built-in browser and its Default profile.  Browser choices from the
    application settings or another project are never inherited here.
    """
    config = copy.deepcopy(webdriver_config or DEFAULT_PROJECT_CONFIG)
    return bool(save_app_state(path, [], variables, config))


__all__ = [
    "DEFAULT_PROJECTS_DIR", "PROJECT_EXTENSION", "create_project",
    "delete_project", "export_project", "import_project", "list_projects",
    "project_matches", "project_name", "project_path", "projects_dir",
    "rename_project",
]
