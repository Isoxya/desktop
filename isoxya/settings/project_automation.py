# -*- coding: utf-8 -*-
"""Which projects may start automatically on this machine.

Enablement belongs to the installation, not to the project file: importing a
project on another machine must not import somebody else's pause.  A missing
entry means enabled, so a new or imported project starts with automatic runs
available.  Manual runs never consult this module.

Paths are stored canonically so the manager and the trigger service agree on
the same project even when one of them received a relative path.
"""

import os

from isoxya.settings import storage

SECTION = "project_automation"
DISABLED_PROJECTS_KEY = "disabled_projects"


def _canonical(path):
    text = str(path or "").strip()
    if not text:
        return ""
    return os.path.normcase(os.path.abspath(os.path.expanduser(text)))


def _disabled_paths():
    section = storage.read_app_settings().get(SECTION)
    if not isinstance(section, dict):
        return []
    values = section.get(DISABLED_PROJECTS_KEY)
    if not isinstance(values, (list, tuple)):
        return []
    result = []
    for value in values:
        path = _canonical(value)
        if path and path not in result:
            result.append(path)
    return result


def _save_disabled(paths):
    """Write the disabled set, keeping every unrelated settings section."""
    data = storage.read_app_settings()
    section = data.get(SECTION)
    if not isinstance(section, dict):
        section = {}
    section[DISABLED_PROJECTS_KEY] = list(paths)
    data[SECTION] = section
    return storage.write_app_settings(data)


def load_project_automation():
    """The normalized per-machine automation state."""
    return {DISABLED_PROJECTS_KEY: _disabled_paths()}


def is_project_enabled(path):
    """Whether automatic runs may start ``path`` on this machine."""
    canonical = _canonical(path)
    if not canonical:
        return True
    return canonical not in _disabled_paths()


def set_project_enabled(path, enabled):
    """Allow or suppress automatic runs for one project.

    Returns ``True`` when the state is already correct or was saved.  Manual
    runs are unaffected either way.
    """
    canonical = _canonical(path)
    if not canonical:
        return False
    disabled = _disabled_paths()
    if bool(enabled):
        if canonical not in disabled:
            return True
        disabled = [item for item in disabled if item != canonical]
    else:
        if canonical in disabled:
            return True
        disabled.append(canonical)
    return _save_disabled(disabled)


def forget_project(path):
    """Remove a project's entry after it is deleted or removed from the list."""
    canonical = _canonical(path)
    if not canonical:
        return False
    disabled = _disabled_paths()
    kept = [item for item in disabled if item != canonical]
    if kept == disabled:
        return True
    return _save_disabled(kept)


def migrate_project(old_path, new_path):
    """Keep a project disabled when it is renamed or moved in the app."""
    old = _canonical(old_path)
    new = _canonical(new_path)
    if not old or not new or old == new:
        return True
    disabled = _disabled_paths()
    if old not in disabled:
        return True
    kept = [item for item in disabled if item != old]
    if new not in kept:
        kept.append(new)
    return _save_disabled(kept)


__all__ = [
    "DISABLED_PROJECTS_KEY", "SECTION", "forget_project",
    "is_project_enabled", "load_project_automation", "migrate_project",
    "set_project_enabled",
]
