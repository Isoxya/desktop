# -*- coding: utf-8 -*-
"""Variable names, which are identifiers rather than sentences."""

import os
import re

from webstudio.variables.types import BY_NAME, base_type

_SPACES = re.compile(r"\s+")


def normalize_name(name):
    """The name a variable is stored under: spaces become underscores.

    A name is an identifier, not a sentence: it is written into ``@name``
    references, conditions and code, where a space would end the name.  A
    command line can carry a space inside a piece, but nothing that reads
    the name later can, so every run of spaces becomes a single ``_``.
    """
    return _SPACES.sub("_", str(name or "").strip())


def name_problem(name):
    """What is wrong with a new variable name, or an empty string.

    The name is read the way it is stored (see :func:`normalize_name`), so
    a name with spaces is accepted and becomes one with underscores.
    """
    text = normalize_name(name)
    if not text:
        return "No variable was named."
    if "/" in text or "." in text:
        return "A variable name cannot hold \".\" or \"/\"."
    if "\\" in text:
        return "A variable name cannot hold a backslash."
    return ""


def name_from_path(path, fallback="file"):
    """A variable name for a dropped file or folder.

    Dots and slashes would stop the name from being read as one path part, so
    every character that is not a letter or digit becomes an underscore.
    Names that start with a digit get a ``var_`` prefix.
    """
    base = os.path.basename(os.path.normpath(str(path or "")))
    name = "".join(c if c.isalnum() else "_" for c in base).lower()
    if not name:
        return fallback
    if name[0].isdigit():
        return f"var_{name}"
    return name


def needs_value(type_name):
    """Whether a value has to be typed for that type."""
    kind = BY_NAME.get(base_type(type_name))
    return bool(kind.needs_value) if kind is not None else True


# --------------------------------------------------------------------------- #
# Describing values and walking containers
