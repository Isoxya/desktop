# -*- coding: utf-8 -*-
"""Recently opened project files, persisted with the application settings."""

import os

from webstudio.project import subflows as subflow_library
from webstudio.projects.library import PROJECT_EXTENSION, list_projects
from webstudio.settings import storage

RECENT_KEY = "recent_projects"
RECENT_LIMIT = 24


def _normalized(path):
    text = str(path or "").strip()
    if not text:
        return ""
    return os.path.abspath(os.path.expanduser(text))


def _available(path):
    """A project file the manager may show right now."""
    return bool(path) \
        and path.lower().endswith(PROJECT_EXTENSION) \
        and os.path.isfile(path) \
        and not subflow_library.is_library_path(path)


def _stored_paths():
    values = storage.read_app_settings().get(RECENT_KEY)
    if not isinstance(values, list):
        return []
    result = []
    for value in values:
        path = _normalized(value)
        if path and path not in result:
            result.append(path)
    return result


def recent_projects():
    """Existing recently opened projects, newest first."""
    return [path for path in _stored_paths() if _available(path)][:RECENT_LIMIT]


def visible_projects(directory=None):
    """Recent files plus managed projects, newest first and deduplicated."""
    paths = list(recent_projects())
    for value in list_projects(directory):
        path = _normalized(value)
        if path not in paths and _available(path):
            paths.append(path)
    return paths


def last_project(default=None):
    """The most recently opened project, or ``default`` when there is none."""
    paths = recent_projects()
    return paths[0] if paths else default


def remember_project(path):
    """Move ``path`` to the front of the recent-project list."""
    path = _normalized(path)
    if not _available(path):
        return False
    stored = _stored_paths()
    paths = [item for item in stored if item != path and _available(item)]
    paths.insert(0, path)
    paths = paths[:RECENT_LIMIT]
    if paths == stored:
        return True
    data = storage.read_app_settings()
    data[RECENT_KEY] = paths
    return storage.write_app_settings(data)


def forget_project(path):
    """Remove ``path`` from the recent-project list."""
    path = _normalized(path)
    paths = _stored_paths()
    kept = [item for item in paths if item != path]
    if kept == paths:
        return True
    data = storage.read_app_settings()
    data[RECENT_KEY] = kept
    return storage.write_app_settings(data)


__all__ = [
    "RECENT_KEY", "RECENT_LIMIT", "forget_project", "last_project",
    "recent_projects", "remember_project", "visible_projects",
]
