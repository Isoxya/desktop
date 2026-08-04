# -*- coding: utf-8 -*-
"""Reading the project, actions, variables, files and folders."""

import base64
import json
import os

from webstudio.actions.tree import walk_actions
from webstudio.command_engine.language import CommandError
from webstudio.utils.text import natural_sort_key
from webstudio import variables as variable_module
from webstudio.variables.tree import (
    VariablePathError, find_variable, walk_path,
)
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
        for key in ("browser", "profile", "default_selector"):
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
        if key not in ("id", "name", "children", "collapsed")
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
    from webstudio.project.subflows import find_subflow, input_rows

    reference = str(arguments.get("id") or arguments.get("name")
                    or arguments.get("subflow") or "").strip()
    if not reference:
        raise ToolError("The subflow id or name is required.")
    subflow = find_subflow(
        getattr(window, "subflows", None) or [], reference)
    if subflow is None:
        raise ToolError(f'There is no subflow called "{reference}".')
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
    from webstudio.project.subflows import input_rows, subflow_output_names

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
            "description": str(subflow.get("subflow_description") or ""),
            "protected": bool(subflow.get("subflow_protected")),
            "inputs": inputs,
            "input_count": len(inputs),
            "outputs": outputs,
            "output_count": len(outputs),
        })
    return {
        "subflows": result,
        "current_context": str(getattr(window, "editor_context", "project")),
        "hint": (
            "Open an unprotected subflow with subflows\\switch_to\\<name>. "
            "Use get_subflow_documentation before editing or calling one."),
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
    documentation["switch_command"] = (
        None if documentation["protected"]
        else f"subflows\\switch_to\\{name}")
    documentation["notes"] = (
        "This subflow is protected. The command engine and AI cannot open "
        "it; the user can still open and edit it manually in the library."
        if documentation["protected"] else
        "After editing, return with subflows\\switch_back."
    )
    return documentation


def _walk_value(variables, value, parts):
    """Follow parsed path parts from an existing variable value."""
    for key in parts:
        if isinstance(key, variable_module.VariableRef):
            key = _resolve_variable_value(variables, key.expression)
        if isinstance(key, str) and isinstance(value, (list, str)):
            try:
                key = int(key.strip())
            except ValueError:
                pass
        value = walk_path(value, [key])
    return value

def _walk_path_from_variables(variables, parts):
    """Resolve the first part as a variable, then follow the rest."""
    base = str(parts[0]) if parts else ""
    if not base:
        raise KeyError("No variable was named.")
    value = _resolve_variable_value(variables, base)
    return _walk_value(variables, value, parts[1:])

def _walk_reference_value(variables, parts):
    """Follow a parsed variable path, resolving ``@name`` subscripts."""
    return _walk_path_from_variables(variables, parts)

def _resolve_variable_value(variables, path):
    """Read a normal variable path, or a folder item such as ``folder[0]``."""
    try:
        return find_variable(variables, path)[2]
    except VariablePathError as original:
        parts = variable_module.reference_parts(path)
        base = str(parts[0]) if parts else ""
        if not base or len(parts) < 2 or base not in variables:
            raise
        try:
            return _walk_reference_value(variables, parts)
        except OSError as exc:
            raise ToolError(f"Could not read '{path}': {exc}") from exc
        except (KeyError, IndexError, TypeError) as exc:
            raise original from exc

def _folder_entry_path(variables, path, index):
    """The variable path of one folder entry, usable by this module.

    A legacy top-level name can contain dots or brackets, so quote it when
    it cannot be written as a plain identifier.
    """
    reference = str(path or "").strip().lstrip("@")
    if isinstance(variables, dict) and reference in variables:
        base = reference if reference.isidentifier() else f"[{reference!r}]"
    else:
        base = reference
    return f"{base}[{index}]"

def _folder_entries(value, path, limit=_FOLDER_ENTRY_LIMIT, variables=None):
    """The first entries of a folder variable, in natural name order."""
    names = sorted(os.listdir(value), key=natural_sort_key)
    entries = []
    for index, name in enumerate(names[:limit]):
        child = os.path.join(value, name)
        entries.append({
            "path": _folder_entry_path(variables, path, index),
            "name": name,
            "value": child,
            "type": "folder" if os.path.isdir(child) else "file",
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
        "value": value,
    }
    if isinstance(value, (dict, list)):
        children = []
        for child_path, _child in variable_module.walk(value, path):
            children.append(child_path)
            if len(children) >= 500:
                break
        result["children"] = children
    elif isinstance(value, str) and os.path.isdir(value):
        try:
            entries, total = _folder_entries(
                value, path, variables=variables)
        except OSError as exc:
            raise ToolError(
                f"Could not read folder '{value}': {exc}") from exc
        result["children"] = [entry["path"] for entry in entries]
        result["entries"] = entries
        result["total_children"] = total
        result["truncated"] = total > len(entries)
    return result

def _folder_entry_root(variables, path):
    """The first folder a variable path walks into, or None.

    ``documents[0]`` and ``documents[0][1]`` are folder entries, not
    arbitrary paths.  Keeping the first folder as the root lets the read
    tool reject a symlinked subfolder that points outside that folder.
    """
    reference = str(path or "").strip().lstrip("@")
    parts = variable_module.reference_parts(reference)
    if len(parts) < 2:
        return None
    root = None
    for end in range(1, len(parts)):
        try:
            value = _walk_reference_value(variables, parts[:end])
        except (KeyError, IndexError, TypeError, OSError,
                VariablePathError, CommandError, ToolError):
            return None
        if root is None and isinstance(value, str) and os.path.isdir(value):
            root = value
    return root

def _read_file_result(value, path):
    """Read a variable's file, keeping the result small and JSON-safe."""
    try:
        size = os.path.getsize(value)
        with open(value, "rb") as handle:
            data = handle.read(_FILE_TEXT_LIMIT + 1)
    except OSError as exc:
        raise ToolError(f"Could not read file '{value}': {exc}") from exc

    truncated = len(data) > _FILE_TEXT_LIMIT
    data = data[:_FILE_TEXT_LIMIT]
    text = data.decode("utf-8", errors="replace")
    if "\x00" in text or text.count("\ufffd") > 1:
        binary = data[:_FILE_BINARY_LIMIT]
        return _trim_file_result({
            "path": path,
            "type": "file",
            "name": os.path.basename(value),
            "file": value,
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
        "name": os.path.basename(value),
        "file": value,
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
    """Read a file or folder only through a project variable path."""
    path = str(arguments.get("path") or "").strip()
    if not path:
        raise ToolError("The variable path is required.")
    variables = getattr(window, "variables", {}) or {}
    # A direct variable value is already something the user put in the
    # project.  A folder walk must stay inside the first folder it enters,
    # so a symlinked subfolder cannot escape that folder.
    direct_lookup = True
    try:
        value = find_variable(variables, path)[2]
    except VariablePathError:
        direct_lookup = False
        try:
            value = _resolve_variable_value(variables, path)
        except (VariablePathError, CommandError) as exc:
            # get_variable can name a folder by a short name, so accept the
            # entry paths it returns even when the base is not top level.
            parts = variable_module.reference_parts(path)
            base = str(parts[0]) if parts else ""
            if len(parts) < 2 or not base:
                raise ToolError(str(exc)) from exc
            try:
                base_value = find_variable(variables, base)[2]
                value = _walk_value(variables, base_value, parts[1:])
            except (VariablePathError, CommandError):
                raise ToolError(str(exc)) from exc
            except OSError as walk_exc:
                raise ToolError(
                    f"Could not read '{path}': {walk_exc}") from walk_exc
            except (KeyError, IndexError, TypeError):
                raise ToolError(str(exc)) from exc
    if not isinstance(value, str) or not value.strip():
        raise ToolError(f"'{path}' is not a file or folder path.")

    root = None if direct_lookup else _folder_entry_root(variables, path)
    if root is not None:
        real_root = os.path.realpath(root)
        real_value = os.path.realpath(value)
        try:
            inside = os.path.commonpath([real_root, real_value]) == real_root
        except ValueError:
            inside = False
        if not inside:
            raise ToolError(
                f"'{path}' points outside the folder variable, so it "
                "cannot be read or listed.")

    if os.path.isdir(value):
        try:
            entries, total = _folder_entries(
                value, path, variables=variables)
        except OSError as exc:
            raise ToolError(
                f"Could not read folder '{value}': {exc}") from exc
        return _trim_folder_result({
            "path": path,
            "type": "folder",
            "folder": value,
            "entries": entries,
            "returned_children": len(entries),
            "total_children": total,
            "truncated": total > len(entries),
            "hint": "Pass an entry's path back to read_project_file.",
        })
    if os.path.isfile(value):
        return _read_file_result(value, path)
    raise ToolError(f"'{path}' is not an existing file or folder.")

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
