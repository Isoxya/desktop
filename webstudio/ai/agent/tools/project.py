# -*- coding: utf-8 -*-
"""Reading the project, actions, variables, files and folders."""

import base64
import json

from webstudio.actions.tree import STRUCTURAL_KEYS, walk_actions
from webstudio.command_engine.language import CommandError
from webstudio.secrets import redact_value
from webstudio.utils.text import natural_sort_key
from webstudio import variables as variable_module
from webstudio.variables.tree import VariablePathError, find_variable
from webstudio.ai.agent.tools.common import (
    ToolError, _JSON_LIMIT, _child_count, _project_locked, _project_name,
    _value_kind,
)

_FOLDER_ENTRY_LIMIT = 100
_FILE_TEXT_LIMIT = 5000
_FILE_BINARY_LIMIT = 5000


def _project_overview(window):
    actions = []
    for action, parent, depth in walk_actions(
            getattr(window, "actions", []) or []):
        action_id = str(action.get("id") or "")
        children = action.get("children")
        child_count = len(children) if isinstance(children, list) else 0
        actions.append({
            "id": action_id,
            "type": str(action.get("name") or ""),
            "parent": (str(parent.get("id") or "")
                       if parent is not None else None),
            "depth": depth,
            "children": child_count,
        })

    variables = []
    for path, value in variable_module.walk(
            getattr(window, "variables", {}) or {}):
        variables.append({
            "path": path,
            "type": _value_kind(value),
            "children": _child_count(value),
        })

    from webstudio.project.subflows import input_rows

    subflows = []
    for subflow in getattr(window, "subflows", None) or []:
        actions_body = subflow.get("actions") or []
        subflows.append({
            "id": str(subflow.get("id") or ""),
            "name": str(subflow.get("name") or ""),
            "path": str(subflow.get("path") or ""),
            "storage": "project" if subflow.get("local") else "library",
            "description": str(subflow.get("subflow_description") or ""),
            "protected": bool(subflow.get("subflow_protected")),
            "inputs": [
                {"name": item["name"], "type": item["type"],
                 "description": item.get("description", "")}
                for item in input_rows(subflow)
            ],
            "action_count": len(list(walk_actions(actions_body))),
        })

    config = getattr(window, "webdriver_config", {}) or {}
    settings = {}
    if isinstance(config, dict):
        for key in ("browser", "profile", "default_selector",
                    "on_run_end_fail", "failure_wait"):
            if key in config:
                settings[key] = config[key]

    project_inputs = [
        {
            "name": str(param.get("name") or ""),
            "type": str(param.get("type") or "text"),
            "required": bool(param.get("required", True)),
            "default": param.get("default", ""),
        }
        for param in getattr(window, "project_inputs", None) or []
        if isinstance(param, dict)
    ]
    project_outputs = [
        str(name) for name in getattr(window, "project_outputs", None) or []
        if str(name)
    ]
    return {
        "project": {
            "name": _project_name(window),
            "path": str(getattr(window, "state_file_path", "") or ""),
            "locked": _project_locked(window),
            "running": bool(getattr(window, "is_running", False)),
            "context": str(getattr(window, "editor_context", "project")),
            "active_subflow": str(
                getattr(window, "active_subflow_id", "") or ""),
            "action_count": len(actions),
            "variable_count": len(variables),
            "subflow_count": len(subflows),
            "inputs": project_inputs,
            "outputs": project_outputs,
        },
        "settings": settings,
        "actions": actions,
        "variables": variables,
        "subflows": subflows,
    }


def _get_action(window, arguments):
    action_id = str(arguments.get("id") or "").strip()
    if not action_id:
        raise ToolError("The action id is required.")
    wanted = action_id.lower()
    found = None
    for action, parent, _depth in walk_actions(
            getattr(window, "actions", []) or []):
        if str(action.get("id") or "").lower() == wanted:
            found = (action, parent)
            break
    if found is None:
        raise ToolError(f"There is no action with the id \"{action_id}\".")
    action, parent = found
    children = action.get("children")
    child_ids = [
        str(child.get("id") or "")
        for child in children
        if isinstance(child, dict)
    ] if isinstance(children, list) else []
    settings = {
        key: value
        for key, value in action.items()
        if key not in STRUCTURAL_KEYS
    }
    return {
        "id": str(action.get("id") or ""),
        "type": str(action.get("name") or ""),
        "parent": str(parent.get("id") or "") if parent is not None else None,
        "children": child_ids,
        "settings": settings,
    }

def _get_subflow(window, arguments):
    """Read one subflow project's exposed inputs and action tree."""
    from webstudio.project.subflows import (
        ensure_subflow_loaded, find_subflow, input_rows,
    )

    reference = str(arguments.get("id") or arguments.get("name")
                    or arguments.get("subflow") or "").strip()
    if not reference:
        raise ToolError("The subflow id or name is required.")
    subflow = find_subflow(
        getattr(window, "subflows", None) or [], reference)
    if subflow is None:
        raise ToolError(f'There is no subflow called "{reference}".')
    subflow = ensure_subflow_loaded(subflow)
    actions = []
    for action, parent, depth in walk_actions(subflow.get("actions") or []):
        actions.append({
            "id": str(action.get("id") or ""),
            "type": str(action.get("name") or ""),
            "parent": (str(parent.get("id") or "")
                       if parent is not None else None),
            "depth": depth,
            "children": len(action.get("children") or []),
        })
    inputs = [
        {"path": item["name"], "type": item["type"],
         "description": item.get("description", "")}
        for item in input_rows(subflow)
    ]
    return {
        "id": str(subflow.get("id") or ""),
        "name": str(subflow.get("name") or ""),
        "path": str(subflow.get("path") or ""),
        "description": str(subflow.get("subflow_description") or ""),
        "protected": bool(subflow.get("subflow_protected")),
        "inputs": inputs,
        "actions": actions,
    }


def _list_subflows(window):
    """List every installed subflow with its inputs and protection state."""
    from webstudio.project.subflows import (
        input_rows, subflow_call_settings, subflow_output_names,
    )

    result = []
    for subflow in getattr(window, "subflows", None) or []:
        inputs = [
            {"name": item["name"], "type": item["type"],
             "description": item.get("description", "")}
            for item in input_rows(subflow)
        ]
        outputs = subflow_output_names(subflow)
        result.append({
            "id": str(subflow.get("id") or ""),
            "name": str(subflow.get("name") or ""),
            "path": str(subflow.get("path") or ""),
            "storage": "project" if subflow.get("local") else "library",
            "description": str(subflow.get("subflow_description") or ""),
            "protected": bool(subflow.get("subflow_protected")),
            "call": subflow_call_settings(subflow),
            "inputs": inputs,
            "input_count": len(inputs),
            "outputs": outputs,
            "output_count": len(outputs),
        })
    return {
        "subflows": result,
        "current_context": str(getattr(window, "editor_context", "project")),
        "hint": (
            "Open a subflow with subflows\\switch_to\\<name>. Use "
            "get_subflow_documentation before editing or calling one. Make "
            "a new one with subflows\\new\\<name>, or move existing "
            "actions into one with subflows\\extract."),
    }


def _get_subflow_documentation(window, arguments):
    """Read the complete documentation for one installed subflow."""
    from webstudio.project.subflows import (
        find_subflow, subflow_documentation,
    )

    reference = str(arguments.get("id") or arguments.get("name")
                    or arguments.get("subflow") or "").strip()
    if not reference:
        raise ToolError("The subflow id or name is required.")
    subflow = find_subflow(
        getattr(window, "subflows", None) or [], reference)
    if subflow is None:
        raise ToolError(f'There is no subflow called "{reference}".')
    documentation = subflow_documentation(subflow)
    if documentation is None:
        raise ToolError(f'There is no subflow called "{reference}".')
    name = documentation["name"]
    documentation["call_action"] = {
        "action": "Call_Subflow",
        "subflow": name,
        "arguments": "\n".join(
            f"{item['name']}=" for item in documentation["inputs"]),
    }
    local = bool(subflow.get("local"))
    documentation["storage"] = "project" if local else "library"
    protected = documentation["protected"] and not local
    documentation["switch_command"] = (
        None if protected else f"subflows\\switch_to\\{name}")
    documentation["notes"] = (
        "This subflow is protected. The command engine and AI cannot open "
        "it; the user can still open and edit it manually in the library."
        if protected else
        "It is part of this project. While it is open, every command "
        "changes the subflow. After editing, return with "
        "subflows\\switch_back.")
    return documentation


def _resolve_variable_value(variables, path):
    """Read a normal variable path such as ``documents[2026][file]``."""
    return find_variable(variables, path)[2]

def _child_path(path, key):
    """A canonical bracket path for one dictionary/list child."""
    parts = variable_module.reference_parts(path)
    return variable_module.format_path(list(parts) + [key])

def _json_value(value):
    """A tool-safe value: file handles become metadata, never bytes."""
    if isinstance(value, variable_module.FileValue):
        return {
            "name": value.name,
            "size": value.size,
            "blob_id": value.blob_id,
            "type": "file",
        }
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    return value

def _folder_entries(value, path, limit=_FOLDER_ENTRY_LIMIT, variables=None):
    """The first entries of a dictionary, in natural key order."""
    if not isinstance(value, dict):
        raise ToolError(f"'{path}' is not a dictionary.")
    names = sorted((str(key) for key in value), key=natural_sort_key)
    by_name = {str(key): key for key in value}
    entries = []
    for name in names[:limit]:
        child = value[by_name[name]]
        entries.append({
            "path": _child_path(path, by_name[name]),
            "name": name,
            "type": _value_kind(child),
            "value": _json_value(child),
        })
    return entries, len(names)

def _get_variable(window, arguments):
    path = str(arguments.get("path") or arguments.get("name") or "").strip()
    if not path:
        raise ToolError("The variable path is required.")
    variables = getattr(window, "variables", {}) or {}
    try:
        value = _resolve_variable_value(variables, path)
    except (VariablePathError, CommandError) as exc:
        raise ToolError(str(exc)) from exc
    if variable_module.is_secret(value):
        return {
            "path": path,
            "type": "secret",
            "value": "***",
            "masked": True,
            "note": "The value is stored outside the project file.",
        }
    result = {
        "path": path,
        "type": _value_kind(value),
        "value": _json_value(value),
    }
    if isinstance(value, dict):
        entries, total = _folder_entries(value, path, variables=variables)
        result["children"] = [entry["path"] for entry in entries]
        result["entries"] = entries
        result["total_children"] = total
        result["truncated"] = total > len(entries)
    elif isinstance(value, list):
        result["children"] = [
            _child_path(path, index) for index in range(min(len(value), 500))
        ]
    return result

def _read_file_result(value, path):
    """Read a file value, keeping the result small and JSON-safe."""
    try:
        size = value.size
        with value.open() as handle:
            data = handle.read(_FILE_TEXT_LIMIT + 1)
    except OSError as exc:
        raise ToolError(f"Could not read file '{value.name}': {exc}") from exc

    truncated = len(data) > _FILE_TEXT_LIMIT
    data = data[:_FILE_TEXT_LIMIT]
    text = data.decode("utf-8", errors="replace")
    if "\x00" in text or text.count("\ufffd") > 1:
        binary = data[:_FILE_BINARY_LIMIT]
        return _trim_file_result({
            "path": path,
            "type": "file",
            "name": value.name,
            "size": size,
            "encoding": "base64",
            "content": base64.b64encode(binary).decode("ascii"),
            "returned_bytes": len(binary),
            "truncated": truncated or len(data) > _FILE_BINARY_LIMIT,
            "note": "Binary file; content is base64.",
        })
    return _trim_file_result({
        "path": path,
        "type": "file",
        "name": value.name,
        "size": size,
        "encoding": "utf-8",
        "content": text,
        "returned_bytes": len(data),
        "truncated": truncated,
    })

def _trim_file_result(result, limit=_JSON_LIMIT):
    """Trim file content until the result fits the tool-result limit."""
    try:
        if len(json.dumps(result, ensure_ascii=False, default=str)) <= limit:
            return result
    except Exception:
        return result
    content = result.get("content")
    if not isinstance(content, str):
        return result
    encoding = result.get("encoding")

    def candidate(length):
        if encoding == "base64":
            length -= length % 4
        value = dict(result)
        value["content"] = content[:length]
        value["truncated"] = True
        if encoding == "base64":
            value["returned_bytes"] = (length // 4) * 3
        else:
            value["returned_bytes"] = len(content[:length].encode("utf-8"))
        return value

    best = candidate(0)
    low, high = 0, len(content)
    while low <= high:
        middle = (low + high) // 2
        value = candidate(middle)
        try:
            size = len(json.dumps(value, ensure_ascii=False, default=str))
        except Exception:
            size = limit + 1
        if size <= limit:
            best = value
            low = middle + 1
        else:
            high = middle - 1
    return best

def _read_project_path(window, arguments):
    """Read a file value or dictionary through a project variable path."""
    path = str(arguments.get("path") or "").strip()
    if not path:
        raise ToolError("The variable path is required.")
    variables = getattr(window, "variables", {}) or {}
    try:
        value = _resolve_variable_value(variables, path)
    except (VariablePathError, CommandError) as exc:
        raise ToolError(str(exc)) from exc
    if isinstance(value, variable_module.FileValue):
        return _read_file_result(value, path)
    if isinstance(value, dict):
        entries, total = _folder_entries(value, path, variables=variables)
        return _trim_folder_result({
            "path": path,
            "type": "dictionary",
            "entries": entries,
            "returned_children": len(entries),
            "total_children": total,
            "truncated": total > len(entries),
            "hint": "Pass an entry's path back to read_project_file.",
        })
    raise ToolError(f"'{path}' is not a file value or dictionary.")

def _trim_folder_result(result, limit=_JSON_LIMIT):
    """Drop folder entries until the result fits the tool-result limit."""
    entries = result.get("entries")
    if not isinstance(entries, list):
        return result
    try:
        if len(json.dumps(result, ensure_ascii=False, default=str)) <= limit:
            return result
    except Exception:
        return result

    def candidate(count):
        value = dict(result)
        value["entries"] = entries[:count]
        value["returned_children"] = count
        value["truncated"] = (
            bool(result.get("truncated")) or count < len(entries))
        return value

    best = candidate(0)
    low, high = 0, len(entries)
    while low <= high:
        middle = (low + high) // 2
        value = candidate(middle)
        try:
            size = len(json.dumps(value, ensure_ascii=False, default=str))
        except Exception:
            size = limit + 1
        if size <= limit:
            best = value
            low = middle + 1
        else:
            high = middle - 1
    return best


def _search_text(value):
    """A searchable string without exposing secrets or file bytes."""
    if isinstance(value, variable_module.FileValue):
        return value.name
    if variable_module.is_secret(value):
        return "***"
    if isinstance(value, (dict, list)):
        try:
            return json.dumps(
                redact_value(_json_value(value)),
                ensure_ascii=False, default=str)
        except Exception:
            return str(value)
    return str(value)


def _shorten(text, limit=200):
    text = str(text or "").replace("\n", " ").strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _search_project(window, arguments):
    """Search actions, variables, settings and subflows by name or value."""
    query = str(arguments.get("query") or arguments.get("text")
                or arguments.get("term") or "").strip()
    if not query:
        raise ToolError("The search query is required.")
    kind = str(arguments.get("kind") or "all").strip().lower()
    kind = kind.replace("_", " ").replace("-", " ")
    kind = {"actions": "action", "variables": "variable",
            "settings": "setting", "subflows": "subflow"}.get(kind, kind)
    if kind not in ("all", "action", "variable", "setting", "subflow"):
        raise ToolError(
            "kind must be all, action, variable, setting, or subflow.")
    try:
        limit = int(arguments.get("limit", 50))
    except (TypeError, ValueError):
        limit = 50
    limit = max(1, min(200, limit))
    needle = query.casefold()
    matches = []

    def add(kind_name, entry):
        if kind in ("all", kind_name):
            matches.append(entry)

    if kind in ("all", "action"):
        for action, parent, depth in walk_actions(
                getattr(window, "actions", []) or []):
            action_id = str(action.get("id") or "")
            action_type = str(action.get("name") or "")
            fields = []
            for key, value in action.items():
                if key in STRUCTURAL_KEYS:
                    continue
                text = _search_text(value)
                if needle in text.casefold():
                    fields.append("%s=%s" % (key, _shorten(text, 160)))
            if (needle not in action_id.casefold()
                    and needle not in action_type.casefold()
                    and not fields):
                continue
            add("action", {
                "kind": "action",
                "id": action_id,
                "type": action_type,
                "parent": (str(parent.get("id") or "")
                           if parent is not None else None),
                "depth": depth,
                "snippet": fields[0] if fields else action_type,
                "matched_fields": fields[:5],
            })

    if kind in ("all", "variable"):
        for path, value in variable_module.walk(
                getattr(window, "variables", {}) or {}):
            text = _search_text(value)
            if (needle not in path.casefold()
                    and needle not in text.casefold()):
                continue
            add("variable", {
                "kind": "variable",
                "path": path,
                "type": _value_kind(value),
                "snippet": _shorten(text),
            })

    if kind in ("all", "setting"):
        config = getattr(window, "webdriver_config", {}) or {}
        if isinstance(config, dict):
            for key, value in config.items():
                text = _search_text(value)
                if (needle not in str(key).casefold()
                        and needle not in text.casefold()):
                    continue
                add("setting", {
                    "kind": "setting",
                    "key": str(key),
                    "value": _shorten(text),
                })

    if kind in ("all", "subflow"):
        from webstudio.project.subflows import input_rows

        for subflow in getattr(window, "subflows", None) or []:
            name = str(subflow.get("name") or "")
            path = str(subflow.get("path") or "")
            description = str(subflow.get("subflow_description") or "")
            inputs = input_rows(subflow)
            input_text = " ".join(
                "%s %s" % (item.get("name", ""),
                           item.get("description", ""))
                for item in inputs)
            haystack = " ".join((name, path, description, input_text))
            if needle not in haystack.casefold():
                continue
            add("subflow", {
                "kind": "subflow",
                "id": str(subflow.get("id") or ""),
                "name": name,
                "path": path,
                "protected": bool(subflow.get("subflow_protected")),
                "description": _shorten(description),
                "inputs": [item.get("name", "") for item in inputs],
            })

    return {
        "query": query,
        "kind": kind,
        "matches": matches[:limit],
        "returned": min(len(matches), limit),
        "total_matches": len(matches),
        "truncated": len(matches) > limit,
        "hint": (
            "Use get_action with an id, get_variable with a path, or "
            "get_subflow with a subflow id for the full entry."),
    }
