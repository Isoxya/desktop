# -*- coding: utf-8 -*-
"""Readiness checks for the variable commands."""

from webstudio import variables as variable_module
from webstudio.command_engine.checks.common import project_is_locked
from webstudio.variables.tree import VariablePathError, find_variable, variable_add_target


def _check_variable_add(provided, project, command):
    """Whether the variable described by the line can be made."""
    if project is not None and project_is_locked(project):
        return False
    type_name = variable_module.base_type(provided.get("type"))
    if type_name not in variable_module.BY_NAME:
        return False

    target = str(provided.get("path") or provided.get("name") or "").strip()
    if not target:
        return False

    value = str(provided.get("value") or "")
    if variable_module.needs_value(type_name):
        if "value" not in provided:
            return False
        if not variable_module.parses(type_name, value):
            return False
    elif value.strip() and not variable_module.parses(type_name, value):
        return False

    if project is None:
        return False

    target_from_name = provided.get("_alias_path") == "name"
    parent_ref = str(provided.get("parent") or "").strip()
    if parent_ref:
        # The older name + parent form.  A path line must not also name a
        # parent; the handler refuses that, and the check keeps it from
        # looking runnable.
        if not target_from_name:
            return False
        try:
            _parent, _key, container = find_variable(
                project.variables, parent_ref)
        except VariablePathError:
            return False
        if isinstance(container, dict):
            name = variable_module.normalize_name(target)
            if variable_module.name_problem(name) or name in container:
                return False
            return True
        return isinstance(container, list)

    if target_from_name:
        name = variable_module.normalize_name(target)
        if variable_module.name_problem(name):
            return False
        if name in project.variables:
            return False
        return True

    try:
        variable_add_target(project.variables, target)
    except VariablePathError:
        return False
    return True


def _check_variable_edit(provided, project, command):
    """Whether the new value fits the variable it is meant for."""
    if project is None or project_is_locked(project):
        return False
    name = str(provided.get("name") or "").strip()
    value = str(provided.get("value") or "")
    if not name:
        return False
    try:
        parent, key, old_value = find_variable(project.variables, name)
    except VariablePathError:
        return False
    if not variable_module.parses_like(value, old_value):
        return False
    rename = str(provided.get("rename") or "").strip()
    if rename:
        new_name = variable_module.normalize_name(rename)
        if variable_module.name_problem(new_name):
            return False
        if isinstance(parent, list):
            if str(new_name) != str(key):
                return False
        elif new_name != key and new_name in parent:
            return False
    return True


def _check_variable_move(provided, project, command):
    """Whether the variable can go above or under the one that was named."""
    if project is None or project_is_locked(project):
        return False
    try:
        parent, key, value = find_variable(
            project.variables, provided.get("name"))
        target_parent, target_key, target = find_variable(
            project.variables, provided.get("target"))
    except VariablePathError:
        return False
    if parent is target_parent and key == target_key:
        return False
    if isinstance(value, (dict, list)):
        return not variable_module.holds_value(value, target)
    return True


def _check_variable_parent(provided, project, command):
    """Whether the variable can go inside the one that was named."""
    if project is None or project_is_locked(project):
        return False
    try:
        parent, key, value = find_variable(project.variables,
                                           provided.get("name"))
        holder, _holder_key, holder_value = find_variable(
            project.variables, provided.get("parent"))
    except VariablePathError:
        return False
    if not isinstance(holder_value, (dict, list)):
        return False
    if variable_module.holds_value(value, holder_value):
        return False
    if isinstance(holder_value, list):
        return True
    return holder is parent or key not in holder_value


def _check_variable_unparent(provided, project, command):
    """Whether the variable sits inside another one, and can come out."""
    if project is None or project_is_locked(project):
        return False
    try:
        parent, key, _value = find_variable(project.variables,
                                            provided.get("name"))
    except VariablePathError:
        return False
    return parent is not project.variables and key not in project.variables


def _check_variable_delete(provided, project, command):
    """Whether the variable to delete is still in the project."""
    if project is None or project_is_locked(project):
        return False
    try:
        find_variable(project.variables, provided.get("name"))
    except VariablePathError:
        return False
    return True


def _check_variable_promote(provided, project, command):
    """Whether a transient value can become a normal variable."""
    if project is None or project_is_locked(project):
        return False
    from webstudio.variables import registry as variable_registry
    name = str(provided.get("name") or "").strip().lstrip("@")
    if not name:
        return False
    entry = variable_registry.find(
        getattr(project, "variable_meta", None) or [], name)
    if entry is None or entry.kind != variable_registry.TRANSIENT:
        return False
    rename = str(provided.get("rename") or "").strip()
    if rename:
        wanted = variable_module.normalize_name(rename)
        if variable_module.name_problem(wanted):
            return False
        if wanted != name and variable_registry.find(
                getattr(project, "variable_meta", None) or [], wanted):
            return False
    return True


CHECKS = {
    "variable.add": _check_variable_add,
    "variable.edit": _check_variable_edit,
    "variable.delete": _check_variable_delete,
    "variable.promote": _check_variable_promote,
    "variable.move": _check_variable_move,
    "variable.parent": _check_variable_parent,
    "variable.unparent": _check_variable_unparent,
}
