# -*- coding: utf-8 -*-
"""The one project schema version this release reads and writes.

Project files are a first-class format from version 1.0.0 onward.  A file
with any other schema version is refused instead of being converted, so old
test data can never be mistaken for a current project.
"""

from webstudio.project.errors import StateLoadError

SCHEMA_VERSION = 1


def _version(value):
    if value in (None, ""):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise StateLoadError(
            f"'schema_version' must be a whole number, got {value!r}.") from exc


def validate_project_data(data):
    """Return ``data`` when it is a version 1 project object.

    The function mutates nothing.  It runs before the action, variable, and
    settings validators so every later step sees the same shape.
    """
    if not isinstance(data, dict):
        raise StateLoadError("The file does not contain a project object.")

    version = _version(data.get("schema_version"))
    if version != SCHEMA_VERSION:
        raise StateLoadError(
            f"This project uses schema version {version}, but this app "
            f"only supports schema version {SCHEMA_VERSION}. Open or create "
            "a project with WebStudio 1.0.0 or later.")
    return data
