# -*- coding: utf-8 -*-
"""Catalog and command help for the tools the model can call."""

from webstudio.actions import registry as action_registry
from webstudio.actions.tree import ActionTreeError, action_path
from webstudio.command_engine.definitions import (
    ACTION_PLACEMENT_KEYS, PLACEMENT_LABELS,
)
from webstudio.command_engine.language import canonical_action_name
from webstudio.ai.agent.tools.common import (
    ToolError, _argument_examples, _parameter_groups, _public_command_line,
    _spec_parameters,
)

def _action_help(window, command_id, action_ref):
    """The exact settings of an action, generated from the action registry."""
    if command_id not in ("actions/add", "actions/edit"):
        raise ToolError(
            "The action argument is only used with actions\\add and "
            "actions\\edit.")
    if not action_ref:
        raise ToolError("Name an action for command help.")

    action_id = None
    if command_id == "actions/add":
        name = canonical_action_name(action_ref)
        spec = action_registry.get_spec(name)
        if spec is None:
            raise ToolError(f"There is no action called \"{action_ref}\".")
    else:
        if window is None:
            raise ToolError(
                "The project is needed to look up an action id for "
                "actions\\edit.")
        try:
            _path, action = action_path(
                getattr(window, "actions", []) or [], action_ref)
        except ActionTreeError as exc:
            if action_registry.get_spec(
                    canonical_action_name(action_ref)) is not None:
                raise ToolError(
                    f"actions\\edit needs an action ID, not the action name "
                    f"\"{action_ref}\". Use project_overview or get_action "
                    "to find the action ID.") from exc
            raise ToolError(str(exc)) from exc
        name = str(action.get("name") or "")
        action_id = str(action.get("id") or action_ref)
        spec = action_registry.get_spec(name)
        if spec is None:
            return {
                "name": name,
                "action_id": action_id,
                "parameters": [],
                "required_settings": [],
                "defaulted_settings": [],
                "optional_settings": [],
                "note": ("This action type is not in the action catalog, so "
                         "its settings cannot be described."),
            }

    params = _spec_parameters(spec)
    groups = _parameter_groups(params)
    result = {
        "name": spec.name,
        "action_id": action_id,
        "group": spec.group,
        "summary": spec.summary,
        "kind": spec.kind,
        "block_role": spec.block_role,
        "danger": bool(spec.danger),
        "notes": spec.notes,
        "positional_arguments": [{
            "key": "action",
            "label": ("Action name" if command_id == "actions/add"
                      else "Action id"),
            "argument": (spec.name if command_id == "actions/add"
                         else action_id),
            "required": True,
        }],
        "parameters": params,
        "required_settings": groups["required"],
        "defaulted_settings": groups["defaulted"],
        "optional_settings": groups["optional"],
        "argument_examples": _argument_examples(
            spec, command_id, params, groups, action_id),
    }
    result["run_command_examples"] = [
        _public_command_line(command_id, arguments)
        for arguments in result["argument_examples"]
    ]
    if command_id == "actions/add":
        result["settings_rule"] = (
            "required_settings have no catalog or project default, so pass "
            "each one as key=value.  A defaulted_settings key may be omitted "
            "and its catalog or project default is used.  optional_settings "
            "may be omitted.")
        result["placement_rule"] = (
            "Optionally use at most one of parent=, under=, or above= to "
            "place the new action.")
        result["placement_settings"] = [
            {
                "key": key,
                "argument": f"{key}=<action id>",
                "label": PLACEMENT_LABELS.get(key, key),
                "required": False,
            }
            for key in ACTION_PLACEMENT_KEYS
        ]
    elif params:
        result["settings_rule"] = (
            "Pass at least one key=value for a setting to change.  Use the "
            "keys and accepted values below; do not repeat settings that "
            "should stay unchanged.  A required setting must not be made "
            "empty.")
    else:
        result["settings_rule"] = (
            "This action has no editable settings, so actions\\edit cannot "
            "change it.")
    return result

def _action_catalog(arguments):
    name = str(arguments.get("name") or "").strip()
    if name:
        spec = action_registry.get_spec(name)
        if spec is None:
            for candidate in action_registry.ACTION_SCHEMA:
                if candidate.lower() == name.lower():
                    spec = action_registry.ACTION_SCHEMA[candidate]
                    break
        if spec is None:
            raise ToolError(f"There is no action called \"{name}\".")
        params = _spec_parameters(spec)
        groups = _parameter_groups(params)
        examples = _argument_examples(
            spec, "actions/add", params, groups)
        return {
            "name": spec.name,
            "group": spec.group,
            "summary": spec.summary,
            "kind": spec.kind,
            "block_role": spec.block_role,
            "danger": bool(spec.danger),
            "notes": spec.notes,
            "params": params,
            "required_settings": groups["required"],
            "defaulted_settings": groups["defaulted"],
            "optional_settings": groups["optional"],
            "add_argument_examples": examples,
            "add_command_examples": [
                _public_command_line("actions/add", arguments)
                for arguments in examples
            ],
            "settings_rule": (
                "required_settings have no catalog or project default, so "
                "pass them explicitly when adding.  defaulted_settings may "
                "be omitted and their catalog or project default is used.  "
                "optional_settings may be left out."),
            "edit_rule": (
                "When editing an existing action, pass at least one "
                "key=value for the settings to change; unchanged settings "
                "do not need to be repeated."),
        }

    groups = []
    for group, entries in action_registry.ACTION_CATALOG.items():
        actions = []
        for action_name, summary in entries:
            spec = action_registry.get_spec(action_name)
            actions.append({
                "name": action_name,
                "summary": summary,
                "block": bool(spec.is_block) if spec is not None else False,
            })
        groups.append({"group": group, "actions": actions})
    return {
        "groups": groups,
        "hint": ("Call get_action_catalog with name=<action name> for the "
                 "exact settings, then get_command_help with id=actions\\add "
                 "or actions\\edit and action=<name or id> for a ready-to-use "
                 "command line."),
    }
