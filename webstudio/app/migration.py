# -*- coding: utf-8 -*-
"""One-time migration from the old ``~/.config/webstudio`` layout.

Older releases used hard-coded paths under ``~/.config`` and ``~/.cache``.
This module copies the durable parts of that tree into the XDG locations used
by the current application:

* settings stay in the config directory;
* projects, subflows and profile archives go to the data directory;
* journals and reports go to the state directory.

The browser working copies, project asset cache and run scratch tree are
deliberately not copied.  They are rebuilt from the durable profile and
project archives and from the current run.

Migration is best effort: a missing or unreadable legacy file never prevents
the application from starting.  A marker makes it idempotent, so a later
launch does not resurrect files the user deleted after migration.
"""

import json
import os

from webstudio.app import paths
from webstudio.utils.files import atomic_copy_file, atomic_write_text

MIGRATION_MARKER = ".migrated-to-xdg"


def default_destinations():
    """The current locations for each durable legacy entry."""
    return {
        "app_settings.json": os.path.join(
            paths.app_config_dir(), "app_settings.json"),
        "projects": os.path.join(paths.app_data_dir(), "projects"),
        "subflows": os.path.join(paths.app_data_dir(), "subflows"),
        "profile_library": os.path.join(
            paths.app_data_dir(), "profile_library"),
        "journals": os.path.join(paths.app_state_dir(), "journals"),
        "reports": os.path.join(paths.app_state_dir(), "reports"),
    }


def _marker_path(destinations):
    settings = destinations.get("app_settings.json")
    if not settings:
        return None
    return os.path.join(os.path.dirname(settings), MIGRATION_MARKER)


def _same_path(first, second):
    try:
        return os.path.samefile(first, second)
    except OSError:
        return os.path.abspath(first) == os.path.abspath(second)


def _copy_file(source, destination):
    if not os.path.isfile(source):
        return False
    if os.path.lexists(destination) or _same_path(source, destination):
        return False
    atomic_copy_file(source, destination)
    return True


def _copy_tree(source, destination):
    """Merge missing files from ``source`` into ``destination``.

    Existing destination files always win.  This matters when a user already
    used a newer release before the migration marker was written.
    """
    if _same_path(source, destination):
        return False
    copied = False
    failed = []

    def walk_error(exc):
        print(f"Could not read a legacy directory: {exc}")
        failed.append(str(exc))

    for root, _directories, files in os.walk(source, onerror=walk_error):
        relative = os.path.relpath(root, source)
        target_root = (destination if relative == os.curdir
                       else os.path.join(destination, relative))
        try:
            os.makedirs(target_root, exist_ok=True)
        except OSError as exc:
            print(f"Could not create {target_root!r}: {exc}")
            failed.append(target_root)
            continue
        for name in files:
            source_path = os.path.join(root, name)
            if not os.path.isfile(source_path):
                # Sockets, FIFOs and device nodes are runtime artefacts, not
                # durable profile or project data.
                continue
            target = os.path.join(target_root, name)
            if os.path.exists(target):
                continue
            try:
                atomic_copy_file(source_path, target)
                copied = True
            except OSError as exc:
                print(f"Could not migrate {name!r}: {exc}")
                failed.append(name)
    if failed:
        raise OSError(
            f"{len(failed)} item(s) could not be migrated from {source}")
    return copied


def _copy_entry(source, destination):
    if not os.path.exists(source):
        return False
    if os.path.isdir(source):
        return _copy_tree(source, destination)
    return _copy_file(source, destination)


def _recent_mapping(source, destinations):
    """Old library roots and their new locations, for recent-project paths."""
    pairs = []
    for name in ("projects", "subflows"):
        destination = destinations.get(name)
        if not destination:
            continue
        old_root = os.path.abspath(os.path.join(source, name))
        new_root = os.path.abspath(destination)
        if old_root != new_root:
            pairs.append((old_root, new_root))
    return pairs


def _remap_recent_path(path, pairs):
    if not isinstance(path, str):
        return path
    absolute = os.path.abspath(os.path.expanduser(path))
    for old_root, new_root in pairs:
        if absolute == old_root:
            return new_root
        prefix = old_root + os.sep
        if absolute.startswith(prefix):
            return new_root + absolute[len(old_root):]
    return path


def _rewrite_recent_projects(source, destinations):
    """Keep recent projects usable after their library files are copied."""
    settings = destinations.get("app_settings.json")
    if not settings or not os.path.isfile(settings):
        return False
    try:
        with open(settings, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        print(f"Could not update recent projects after migration: {exc}")
        return False
    recent = data.get("recent_projects") if isinstance(data, dict) else None
    if not isinstance(recent, list):
        return False

    pairs = _recent_mapping(source, destinations)
    rewritten = [_remap_recent_path(path, pairs) for path in recent]
    if rewritten == recent:
        return False
    data["recent_projects"] = rewritten
    try:
        atomic_write_text(settings, json.dumps(data, indent=4))
    except OSError as exc:
        print(f"Could not save updated recent projects: {exc}")
        return False
    return True


def _write_marker(marker):
    if not marker:
        return
    try:
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        atomic_write_text(marker, "WebStudio migrated its old files.\n")
    except OSError as exc:
        print(f"Could not record the data migration: {exc}")


def migrate_legacy_data(source=None, destinations=None):
    """Copy old-style application data into its XDG locations.

    ``source`` and ``destinations`` are injectable for tests.  The function
    returns the names of the entries it found in the legacy tree; returning an
    empty list means there was nothing to migrate (or it was already done).
    """
    source = os.path.abspath(os.path.expanduser(
        source or paths.legacy_config_dir()))
    destinations = dict(destinations or default_destinations())
    marker = _marker_path(destinations)

    if marker and os.path.exists(marker):
        return []
    if not os.path.isdir(source):
        # A fresh install has no old tree.  Record the migration as done so
        # later launches do not keep looking for it.
        _write_marker(marker)
        return []

    migrated = []
    failed = False
    for name, destination in destinations.items():
        if name == "app_settings.json":
            continue
        try:
            if _copy_entry(os.path.join(source, name), destination):
                migrated.append(name)
        except OSError as exc:
            print(f"Could not migrate {name!r}: {exc}")
            failed = True

    settings_source = os.path.join(source, "app_settings.json")
    settings_destination = destinations.get("app_settings.json")
    if settings_destination:
        try:
            if _copy_file(settings_source, settings_destination):
                migrated.append("app_settings.json")
        except OSError as exc:
            print(f"Could not migrate the application settings: {exc}")
            failed = True

    _rewrite_recent_projects(source, destinations)
    if failed:
        # Keep the marker unwritten so the next launch can retry the entries
        # that could not be copied.  The application still starts normally.
        print("Some old files could not be migrated; the next launch will retry.")
    else:
        _write_marker(marker)
    return migrated


__all__ = [
    "MIGRATION_MARKER", "default_destinations", "migrate_legacy_data",
]
