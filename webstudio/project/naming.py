# -*- coding: utf-8 -*-
"""Valid project names and file-name helpers."""

import os

def is_safe_project_name(name):
    """Reject names that would escape the projects directory or be ambiguous."""
    if not name or name.strip() != name or name in (".", ".."):
        return False
    if name.startswith("."):
        return False
    if os.sep in name or "/" in name or "\\" in name:
        return False
    if os.altsep and os.altsep in name:
        return False
    return True


def strip_project_extension(name):
    """The bare project name, with a trailing ``.webstudio`` removed."""
    name = str(name or "")
    if name.endswith(".webstudio"):
        return name[: -len(".webstudio")]
    return name
