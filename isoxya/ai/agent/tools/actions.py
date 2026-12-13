# -*- coding: utf-8 -*-
"""Catalog and command help for the tools the model can call."""

import difflib
import re

from isoxya.actions import registry as action_registry
from isoxya.actions.tree import (
    STRUCTURAL_KEYS, ActionTreeError, action_path, split_action_placement,
    walk_actions,
)
from isoxya.command_engine.builders import action_with_settings
from isoxya.command_engine.definitions import (
    ACTION_PLACEMENT_KEYS, PLACEMENT_LABELS,
)
from isoxya.command_engine.language import canonical_action_name
from isoxya.ai.agent.tools.common import (
    ToolError, _argument_examples, _parameter_groups, _public_command_line,
    _spec_parameters, _written_action_settings,
)

_CATALOG_MATCH_LIMIT = 30

# Natural-language intents the model is likely to use before it knows the
# action catalog.  These are hints, not aliases: the catalog name is still the
# only thing the command engine accepts.
INTENT_SYNONYMS = {
    "click": "Press_Element",
    "click element": "Press_Element",
    "type": "Type_Text",
    "type text": "Type_Text",
    "typing": "Type_Text",
    "open": "Open_URL",
    "open url": "Open_URL",
    "navigate": "Open_URL",
    "go to": "Open_URL",
    "sleep": "Wait",
    "pause": "Wait",
    "wait": "Wait_for_Element_Visible",
    "select": "Select_Dropdown_Option",
    "hover": "Hover_Over_Element",
    "double click": "Double_Click_Element",
    "right click": "Right_Click_Element",
    "press key": "Press_Key",
    "press element": "Press_Element",
    "ai": "Prompt_AI",
    "llm": "Prompt_AI",
    "screenshot": "Take_Screenshot",
}


def _canonical_intent(reference):
    text = str(reference or "").strip()
    # An exact catalog name always wins over a natural-language synonym.
    # In particular, ``wait`` is the Wait action, not the longer
    # Wait_for_Element_Visible action.
    if action_registry.get_spec(canonical_action_name(text)) is not None:
        return text
    return INTENT_SYNONYMS.get(text.lower(), text)


def _catalog_names():
    names = set(action_registry.ACTION_SCHEMA)
    for entries in action_registry.ACTION_CATALOG.values():
        names.update(name for name, _summary in entries)
    return sorted(names)


def _nearest_actions(reference, limit=3):
    """Action names close to a reference, for an unknown-name error."""
    text = str(reference or "").strip()
    if not text:
        return []
    canonical = _canonical_intent(text)
    tokens = _catalog_tokens(canonical)
    names = set(_catalog_names())
    matches = []
    if tokens & {"ai", "llm", "chat", "chatgpt", "generate"}:
        matches.append("Prompt_AI")
    if tokens & {"sleep", "pause"}:
        matches.append("Wait")
    for name in difflib.get_close_matches(
            canonical, sorted(names), n=limit, cutoff=0.45):
        if name not in matches:
            matches.append(name)
    lowered = canonical.lower()
    for name in sorted(names):
        if len(matches) >= limit:
            break
        if name.lower() == lowered or name in matches:
            continue
        if lowered in name.lower() or name.lower() in lowered:
            matches.append(name)
    return [name for name in matches if name in names][:limit]


def _unknown_action_error(reference):
    suggestions = _nearest_actions(reference)
    hint = (
        " Did you mean %s?" % " or ".join(suggestions)
        if suggestions else "")
    return ToolError(
        f'There is no action called "{reference}".{hint} '
        f'Use help query={reference} to search the action catalog.')


def _blank_setting(value):
    if isinstance(value, str):
        return not value.strip()
    return value is None or value == [] or value == {}


def _settings_action(window, command_id, pieces):
    """The action a successful add/edit will leave in the project."""
    if window is None or not pieces:
        return None
    if command_id == "actions/add":
        name = canonical_action_name(str(pieces[0]))
        if action_registry.get_spec(name) is None:
            return None
        settings, _placement = split_action_placement(
            _written_action_settings(pieces[1:]))
        return action_with_settings(window, {"name": name}, settings)
    if command_id == "actions/edit":
        try:
            _path, action = action_path(
                getattr(window, "actions", []) or [], pieces[0])
        except ActionTreeError:
            return None
        settings = _written_action_settings(pieces[1:])
        if not settings:
            return None
        return action_with_settings(window, action, settings)
    return None


def _missing_required_note(window, command_id, pieces):
    """A warning for an unfinished add/edit; it never blocks the command."""
    if command_id not in ("actions/add", "actions/edit"):
        return ""
    action = _settings_action(window, command_id, pieces)
    if action is None:
        return ""
    spec = action_registry.get_spec(str(action.get("name") or ""))
    if spec is None:
        return ""
    missing = [
        param.key for param in spec.params_with_retry
        if param.required and _blank_setting(action.get(param.key))
    ]
    if not missing:
        return ""
    keys = ", ".join(missing)
    return (
        f"This card is unfinished: missing required setting(s): {keys}. "
        "It cannot run until they are set. Use help with "
        'id="actions\\edit" and action=<action id> to get the exact edit '
        "command.")


def _action_help(window, command_id, action_ref):
    """The exact settings of an action, generated from the action registry."""
    if command_id not in ("actions/add", "actions/execute", "actions/edit"):
        raise ToolError(
            "The action argument is used with actions\\add, "
            "actions\\execute, and actions\\edit.")
    if not action_ref:
        raise ToolError("Name an action for command help.")

    action_ref = _canonical_intent(action_ref)
    action_id = None
    if command_id in ("actions/add", "actions/execute"):
        name = canonical_action_name(action_ref)
        spec = action_registry.get_spec(name)
        if spec is None:
            raise _unknown_action_error(action_ref)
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
                    f"\"{action_ref}\". Use project or inspect to find the "
                    "action ID.") from exc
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
            "label": (
                "Action id" if command_id == "actions/edit"
                else "Action name"),
            "argument": (
                action_id if command_id == "actions/edit" else spec.name),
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
    if command_id == "actions/edit":
        result["current_settings"] = {
            key: value for key, value in action.items()
            if key not in STRUCTURAL_KEYS
        }
        result["edit_rule"] = (
            "Pass only the settings that should change. The example shows "
            "one valid setting; replace its value and add other key=value "
            "pairs as needed.")
    if command_id in ("actions/add", "actions/execute"):
        result["settings_rule"] = (
            "required_settings have no catalog or project default, so pass "
            "each one as key=value.  A defaulted_settings key may be omitted "
            "and its catalog or project default is used.  optional_settings "
            "may be omitted.")
        if command_id == "actions/add":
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
        else:
            result["transient_rule"] = (
                "actions\\execute builds one detached action and runs it in "
                "the current browser. It does not assign an id, insert into "
                "the project, or add undo history. Placement keys are "
                "refused.")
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


def _find_action(window, action_id):
    wanted = str(action_id or "").strip().lower()
    for action, _parent, _depth in walk_actions(
            getattr(window, "actions", []) or []):
        if str(action.get("id") or "").lower() == wanted:
            return action
    raise ToolError(f'There is no action with the id "{action_id}".')


def _schema_result(spec, groups):
    return {
        "name": spec.name,
        "group": spec.group,
        "summary": spec.summary,
        "kind": spec.kind,
        "block_role": spec.block_role,
        "danger": bool(spec.danger),
        "notes": spec.notes,
        "required_settings": groups["required"],
        "defaulted_settings": groups["defaulted"],
        "optional_settings": groups["optional"],
        "settings_rule": (
            "Pass required_settings explicitly. defaulted_settings may be "
            "omitted and their catalog or project default is used. "
            "optional_settings may be left out."),
    }


def _write_call(command_id, arguments):
    if not arguments:
        return None
    line = _public_command_line(command_id, arguments)
    return {
        "tool": "run_command",
        "arguments": {"commands": [line]},
        "command": line,
    }


def _catalog_tokens(text):
    return set(re.findall(r"[a-z0-9]+", str(text or "").lower()))


def _group_matches(query, group_name):
    """Match group tokens exactly, with a substring fallback for longer text."""
    text = str(query or "").strip().lower()
    if not text:
        return True
    name = str(group_name or "").lower()
    tokens = _catalog_tokens(text)
    if tokens and tokens <= _catalog_tokens(name):
        return True
    return len(text) >= 3 and text in name


def _catalog_score(query, action_name, group_name, summary):
    """Rank a catalog match so a short word like AI finds the AI group first."""
    if not query:
        return 0
    text_query = query.lower()
    tokens = _catalog_tokens(text_query)
    name = action_name.lower()
    group = group_name.lower()
    text = str(summary or "").lower()
    if text_query == name:
        return 1000
    if text_query == group:
        return 950
    score = 0
    if tokens and tokens <= _catalog_tokens(name):
        score = max(score, 900)
    if tokens and tokens <= _catalog_tokens(group):
        score = max(score, 850)
    if tokens and tokens <= _catalog_tokens(text):
        score = max(score, 700)
    if text_query in name:
        score = max(score, 500)
    if text_query in group:
        score = max(score, 450)
    if text_query in text:
        score = max(score, 300)
    return score


def _compact_catalog(query="", group=""):
    query = str(query or "").strip().lower()
    group = str(group or "").strip().lower()
    found = []
    order = 0
    for group_name, entries in action_registry.ACTION_CATALOG.items():
        if not _group_matches(group, group_name):
            continue
        for action_name, summary in entries:
            spec = action_registry.get_spec(action_name)
            spec_summary = str(getattr(spec, "summary", "") or "")
            score = _catalog_score(
                query, action_name, group_name,
                " ".join((summary, spec_summary)))
            if query and not score:
                continue
            found.append((score, order, {
                "name": action_name,
                "group": group_name,
                "summary": summary,
                "block": bool(spec.is_block) if spec is not None else False,
            }))
            order += 1
    if query and found:
        best = max(item[0] for item in found)
        if best >= 850:
            minimum = 700
        elif best >= 700:
            minimum = 700
        elif best >= 500:
            minimum = 500
        else:
            minimum = 1
        found = [item for item in found if item[0] >= minimum]
    total = len(found)
    found.sort(key=lambda item: (-item[0], item[1]))
    matches = [item[2] for item in found[:_CATALOG_MATCH_LIMIT]]
    return {
        "query": query,
        "group": group,
        "total": total,
        "returned": len(matches),
        "actions": matches,
        "truncated": total > len(matches),
        "hint": (
            "Call help with id=actions\\execute (run now) or "
            "id=actions\\add (save) and action=<action> to get its exact "
            "settings and a ready-to-run command in one call. An action "
            "name is not a command id; put it in action=, not id."),
    }


def _action_catalog(window, arguments):
    name = _canonical_intent(
        str(arguments.get("name") or "").strip())
    if name:
        spec = action_registry.get_spec(name)
        if spec is None:
            for candidate in action_registry.ACTION_SCHEMA:
                if candidate.lower() == name.lower():
                    spec = action_registry.ACTION_SCHEMA[candidate]
                    break
        if spec is None:
            raise _unknown_action_error(name)
        params = _spec_parameters(spec)
        groups = _parameter_groups(params)
        result = _schema_result(spec, groups)
        examples = _argument_examples(
            spec, "actions/add", params, groups)
        result["command_examples"] = [
            _public_command_line("actions/add", values)
            for values in examples
        ]
        result["run_command_call"] = _write_call(
            "actions/add", examples[0] if examples else None)
        result["edit_rule"] = (
            "When editing, pass the action ID instead of name; the result "
            "includes the current settings and an edit example.")
        return result

    action_id = str(arguments.get("id") or "").strip()
    if action_id:
        action = _find_action(window, action_id)
        action_name = str(action.get("name") or "").strip()
        spec = action_registry.get_spec(action_name)
        if spec is None:
            raise ToolError(
                f'The action "{action_name}" has no catalog entry.')
        params = _spec_parameters(spec)
        groups = _parameter_groups(params)
        result = _schema_result(spec, groups)
        result["action_id"] = action_id
        result["current_settings"] = {
            key: value for key, value in action.items()
            if key not in STRUCTURAL_KEYS
        }
        examples = _argument_examples(
            spec, "actions/edit", params, groups, action_id=action_id)
        result["command_examples"] = [
            _public_command_line("actions/edit", values)
            for values in examples
        ]
        result["run_command_call"] = _write_call(
            "actions/edit", examples[0] if examples else None)
        result["edit_rule"] = (
            "Pass only the settings that should change. The example shows "
            "one valid setting; replace its value and add other key=value "
            "pairs as needed.")
        return result

    query = str(arguments.get("query") or arguments.get("text") or "").strip()
    group = str(arguments.get("group") or "").strip()
    if query or group:
        return _compact_catalog(query=query, group=group)

    groups = []
    total = 0
    for group_name, entries in action_registry.ACTION_CATALOG.items():
        names = []
        for action_name, _summary in entries:
            names.append(action_name)
            total += 1
        groups.append({"group": group_name, "actions": names})
    return {
        "groups": groups,
        "total": total,
        "hint": (
            "This is the compact name list. Pass query=<words> or "
            "group=<group> for summaries, or name=<action> for exact "
            "settings and a ready-to-run command in one call. Pass "
            "id=<action id> for an edit example and the current settings."),
    }
