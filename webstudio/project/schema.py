# -*- coding: utf-8 -*-
"""Project schema versions this release reads and writes.

Version 1 stored values in ``variables`` and their identity in a separate
``variable_meta`` list.  Version 2 stores one record per variable in
``variables``, so a value and its metadata cannot drift apart.  Version 1 is
read as a migration input and version 2 is written; other versions are
refused rather than guessed at.
"""

from webstudio.project.errors import StateLoadError

SCHEMA_VERSION = 2
READABLE_SCHEMA_VERSIONS = (1, SCHEMA_VERSION)


def _version(value):
    if value in (None, ""):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise StateLoadError(
            f"'schema_version' must be a whole number, got {value!r}.") from exc


def validate_project_data(data):
    """Return ``data`` when it is a readable project object.

    The function mutates nothing.  It runs before the action, variable, and
    settings validators so every later step sees the same shape.
    """
    if not isinstance(data, dict):
        raise StateLoadError("The file does not contain a project object.")

    version = _version(data.get("schema_version"))
    if version not in READABLE_SCHEMA_VERSIONS:
        supported = " or ".join(str(item) for item in READABLE_SCHEMA_VERSIONS)
        raise StateLoadError(
            f"This project uses schema version {version}, but this app "
            f"only supports schema version {supported}. Open or create "
            "a project with WebStudio 1.0.0 or later.")
    return data
