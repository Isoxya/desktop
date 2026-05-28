# -*- coding: utf-8 -*-
"""Readiness checks for the subflow commands."""

import os

from webstudio.actions.tree import ActionTreeError, action_path
from webstudio.command_engine.checks.common import project_is_locked
from webstudio.project.subflows import find_subflow


def _subflows(project):
    return getattr(project, "subflows", None) or []


def _name_taken(subflows, name):
    wanted = str(name or "").strip().lower()
    return any(str(item.get("name") or "").strip().lower() == wanted
               for item in subflows)


def _check_add(provided, project, command):
    if project is None or project_is_locked(project):
        return False
    name = str(provided.get("name") or "").strip()
    return bool(name) and not _name_taken(_subflows(project), name)


def _check_rename(provided, project, command):
    if project is None or project_is_locked(project):
        return False
    subflow = find_subflow(_subflows(project), provided.get("subflow"))
    name = str(provided.get("name") or "").strip()
    return bool(subflow and name
                and not _name_taken(_subflows(project), name))


def _check_delete(provided, project, command):
    if project is None or project_is_locked(project):
        return False
    return find_subflow(_subflows(project), provided.get("subflow")) is not None


def _check_extract(provided, project, command):
    if project is None or project_is_locked(project):
        return False
    try:
        action_path(project.actions, provided.get("action"))
    except ActionTreeError:
        return False
    name = str(provided.get("name") or "").strip()
    if name and _name_taken(_subflows(project), name):
        return False
    return True


def _check_import(provided, project, command):
    if project is None or project_is_locked(project):
        return False
    path = str(provided.get("path") or "").strip()
    return bool(path and os.path.isfile(path))


def _check_export(provided, project, command):
    if project is None or project_is_locked(project):
        return False
    subflow = find_subflow(_subflows(project), provided.get("subflow"))
    path = str(provided.get("path") or "").strip()
    return bool(subflow and path)


CHECKS = {
    "subflow.add": _check_add,
    "subflow.rename": _check_rename,
    "subflow.delete": _check_delete,
    "subflow.extract": _check_extract,
    "subflow.import": _check_import,
    "subflow.export": _check_export,
}
