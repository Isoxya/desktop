# -*- coding: utf-8 -*-
"""Builders that write the text of a command line.

Dialogs and the palette use these so every path writes the same syntax and
escapes the separator in exactly one place.
"""

from webstudio.actions.registry import get_spec, normalize_action
from webstudio.actions.spec import RETRY_PARAMS
from webstudio.command_engine.language import (
    SEPARATOR, CommandError, escape_piece,
)
from webstudio.settings.encoding import (
    coerce_setting, encode_setting, encode_value,
)


def settings_command(settings):
    """A ``settings\\set`` line for ``(key, value)`` pairs."""
    items = settings.items() if isinstance(settings, dict) else settings
    pieces = ["settings", "set"]
    for key, value in items:
        pieces.append(f"{key}={value}")
    return SEPARATOR.join(escape_piece(piece) for piece in pieces)


def _variable_line(*pieces):
    return SEPARATOR.join(escape_piece(piece) for piece in pieces)


def variable_add_command(name, type_name, value=None, parent=None, path=None):
    """The command line that makes a variable or a container item.

    A path is the preferred form: ``cfg.email`` adds a key, ``items[]``
    appends to a list, and ``name`` adds a top-level variable.  The
    name/parent form is kept for older callers.
    """
    if path is not None:
        pieces = ["variables", "add", f"path={path}",
                  f"type={type_name}", f"value={encode_value(value)}"]
    else:
        pieces = ["variables", "add", f"name={name}",
                  f"type={type_name}", f"value={encode_value(value)}"]
        if parent:
            pieces.append(f"parent={parent}")
    return _variable_line(*pieces)


def variable_edit_command(reference, value, rename=None):
    """The command line that changes a variable's value or name."""
    pieces = ["variables", "edit", str(reference),
              f"value={encode_value(value)}"]
    if rename is not None:
        pieces.append(f"rename={rename}")
    return _variable_line(*pieces)


def variable_delete_command(reference):
    """The command line that takes a variable or item out."""
    return _variable_line("variables", "delete", str(reference))


def variable_move_command(reference, target, place="above"):
    """The command line that moves a variable beside another one."""
    verb = "move_under" if str(place).lower() == "under" else "move_above"
    return _variable_line("variables", verb, str(reference), str(target))


def variable_parent_command(reference, parent):
    """The command line that puts a variable inside a container."""
    return _variable_line("variables", "parent", str(reference), str(parent))


def subflow_add_command(name):
    """The command line that creates an empty subflow project."""
    return _variable_line("subflows", "add", f"name={name}")


def subflow_import_command(path):
    """The command line that adds a project file to the subflow library."""
    return _variable_line("subflows", "import", f"path={path}")


def subflow_export_command(reference, path):
    """The command line that copies a subflow project to a file."""
    return _variable_line("subflows", "export", str(reference),
                          f"path={path}")


def action_command(action, is_new=False):
    """The command line that adds or changes an action.

    A dialog builds the whole action, asks for this line, and lets the
    command engine carry it out.  Every setting of the schema is written, so
    the line says exactly what the form showed -- including a setting the
    user emptied.
    """
    name = str(action.get("name") or "")
    spec = get_spec(name)
    if spec is None:
        raise CommandError(f"There is no action called \"{name}\".")

    if is_new:
        pieces = ["actions", "add", name]
    else:
        action_id = str(action.get("id") or "").strip()
        if not action_id:
            raise CommandError("This action has no id, so it cannot be changed.")
        pieces = ["actions", "edit", action_id]

    for param in spec.params:
        value = action.get(param.key, param.default)
        pieces.append(f"{param.key}={encode_setting(param, value)}")
    for param in RETRY_PARAMS:
        if param.key in action:
            value = action.get(param.key, param.default)
            pieces.append(f"{param.key}={encode_setting(param, value)}")
    return SEPARATOR.join(escape_piece(piece) for piece in pieces)


def project_defaults(project, name):
    """The settings a project chooses for an action.

    A setting may name a project setting it follows (the default selector,
    for example); the project's value is used when the action does not give
    one.
    """
    config = getattr(project, "webdriver_config", None)
    spec = get_spec(name)
    if not isinstance(config, dict) or spec is None:
        return {}
    return {param.key: config[param.project_default]
            for param in spec.params
            if param.project_default and config.get(param.project_default)}


def action_with_settings(project, action, settings):
    """An action with the project's choices and the written settings applied.

    What the action already holds wins over the project's choice, except
    where it holds nothing; what was written wins over both.  The schema
    fills in the rest.
    """
    merged = dict(action)
    for key, value in project_defaults(
            project, str(merged.get("name") or "")).items():
        if merged.get(key) in (None, ""):
            merged[key] = value
    spec = get_spec(str(merged.get("name") or ""))
    for key, value in settings.items():
        param = spec.param(key) if spec is not None else None
        if param is None and spec is not None:
            for candidate in spec.params_with_retry:
                if key in candidate.aliases:
                    param = candidate
                    break
        target_key = param.key if param is not None else key
        merged[target_key] = coerce_setting(param, value)
    return normalize_action(merged)


def setting_keys(name, settings):
    """The settings a line gives, with legacy spellings turned into keys."""
    keys = set(settings)
    spec = get_spec(name)
    if spec is not None:
        for param in spec.params_with_retry:
            if param.key in settings or any(
                    alias in settings for alias in param.aliases):
                keys.add(param.key)
    return keys
