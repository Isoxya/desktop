# -*- coding: utf-8 -*-
"""Project schema version and the migration entry point.

Migrations are small, ordered functions.  A project written by a newer app is
refused instead of being silently downgraded.
"""

from webstudio.project.errors import StateLoadError

SCHEMA_VERSION = 7


def _version(value):
    if value in (None, ""):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise StateLoadError(
            f"'schema_version' must be a whole number, got {value!r}.") from exc


def migrate_project_data(data):
    """Return project data at :data:`SCHEMA_VERSION`.

    The function mutates and returns ``data``.  It runs before the action,
    variable, and settings validators so every later step sees one shape.
    """
    if not isinstance(data, dict):
        raise StateLoadError("The file does not contain a project object.")

    version = _version(data.get("schema_version"))
    if version > SCHEMA_VERSION:
        raise StateLoadError(
            f"This project uses schema version {version}, but this app "
            f"supports up to {SCHEMA_VERSION}. Update WebStudio first.")

    # Version 0 is every project written before the version field existed.
    # It already loads through the normal normalizers, so this first migration
    # only records the version.
    if version < 1:
        data["schema_version"] = 1
        version = 1

    # Version 2 added project-level inputs and outputs.  Subflows are now
    # app-level project files, so version 3 drops the embedded subflow list.
    if version < 2:
        data.setdefault("inputs", [])
        data.setdefault("outputs", [])
        data["schema_version"] = 2
        version = 2

    if version < 3:
        data.pop("subflows", None)
        data["schema_version"] = 3
        version = 3

    # Version 4 adds the optional subflow input selection.  Older projects
    # keep ``None`` here, which means "expose every top-level variable".
    if version < 4:
        data.setdefault("subflow_inputs", None)
        data["schema_version"] = 4
        version = 4

    # Version 5 adds the reserved subflow protection flag.  Older and
    # non-subflow projects keep ``None`` here, which is treated as false.
    if version < 5:
        data.setdefault("subflow_protected", None)
        data["schema_version"] = 5
        version = 5

    # Version 6 adds a subflow description and per-input descriptions.  They
    # remain ``None`` on projects that never set them.
    if version < 6:
        data.setdefault("subflow_description", None)
        data.setdefault("subflow_input_descriptions", None)
        data["schema_version"] = 6
        version = 6

    # Version 7 replaces string file/folder paths with lazy FileValue handles
    # and dictionaries.  Existing path values are converted by the archive
    # writer when they still point to a real file or folder.
    if version < 7:
        data["schema_version"] = 7
        version = 7

    data["schema_version"] = SCHEMA_VERSION
    return data
