# -*- coding: utf-8 -*-
"""Shared tool errors, command ids, limits and small result helpers."""

import json
import os

from isoxya.actions import registry as action_registry
from isoxya.command_engine.language import SEPARATOR, escape_piece
from isoxya.secrets import is_secret, redact_value
from isoxya.utils.text import truthy as _as_bool  # noqa: F401 - re-exported for tool modules


class ToolError(Exception):
    """A tool call that the agent can answer and try again."""


AGENT_COMMAND_IDS = (
    "actions/add",
    "actions/execute",
    "actions/edit",
    "actions/delete",
    "actions/parent",
    "actions/unparent",
    "actions/move_above",
    "actions/move_under",
    "variables/add",
    "variables/edit",
    "variables/delete",
    "variables/parent",
    "variables/unparent",
    "variables/move_above",
    "variables/move_under",
    "edit/undo",
    "edit/redo",
    "edit/save",
    "edit/copy_to_clipboard",
    "edit/paste",
    "settings/set",
    "subflows/switch_to",
    "subflows/switch_back",
    "subflows/new",
    "subflows/extract",
    "subflows/rename",
    "subflows/delete",
    "run/action",
    "run/document",
    "run/stop",
)
_AGENT_COMMAND_SET = set(AGENT_COMMAND_IDS)

# Tool results are part of every later request.  Keep the default result
# small enough to leave room for the plan and several probe results; a tool
# that needs more can still ask for a narrower query or a specific id.
_JSON_LIMIT = 8000
_PROJECT_JSON_LIMIT = 8000
_THOUGHT_LIMIT = 2000

_BROWSER_TOOL_NAMES = ("browser_read",)
_BROWSER_ACTIONS = ("click", "type", "select", "press_key", "scroll",
                    "open_url", "hover", "double_click", "right_click",
                    "drag", "evaluate")
_BROWSER_SELECTOR_TYPES = (
    "css", "xpath", "shadow_css", "shadow_text", "id", "name",
    "class_name", "tag_name", "link_text", "partial_link_text",
)
_BROWSER_WAIT_CONDITIONS = (
    "ready_state", "not_loading", "selector", "text", "url_contains",
    "title_contains", "time",
)
_BROWSER_WAIT_STATES = ("present", "visible", "clickable", "invisible")
_AGENT_MODE_TOOL_NAMES = frozenset({
    "thought", "ask_user", "help", "run_command", "browser_read",
})

def _public_command_id(command_id):
    """The command id as the user writes it, with a backslash."""
    return str(command_id or "").replace("/", SEPARATOR)

def _public_command_line(command_id, arguments):
    """Build the exact command-palette line the user would type."""
    kind, separator, verb = str(command_id).partition("/")
    if not separator or not kind or not verb:
        raise ToolError(f"\"{command_id}\" is not a command id.")
    pieces = [kind, verb]
    pieces.extend(str(item) for item in arguments)
    return SEPARATOR.join(
        escape_piece(piece) for piece in pieces)

def _internal_command_id(command_id):
    """Accept the public id, the internal id, or a JSON-escaped double.

    A provider sends tool arguments as JSON, so one backslash in the value is
    written as two in the raw request.  Models sometimes copy the escaped
    spelling back into the next call.  Collapsing a repeated separator here
    recovers that call instead of reporting that the command does not exist.
    """
    text = str(command_id or "").strip()
    normalized = text.replace(SEPARATOR, "/")
    while "//" in normalized:
        normalized = normalized.replace("//", "/")
    if normalized in _AGENT_COMMAND_SET:
        return normalized
    return text

def _json_result(value, limit=_JSON_LIMIT, indent=2):
    """Encode a tool result with indentation when it stays inside the limit.

    Small and medium reads are easier for the model to scan when keys and
    nested values are on separate lines.  A result that would grow past the
    context budget falls back to compact JSON, so indentation never pushes a
    large browser tree or project overview over the limit.
    """
    try:
        clean = redact_value(value)
        pretty = json.dumps(
            clean, ensure_ascii=False, default=str, indent=indent)
        compact = json.dumps(clean, ensure_ascii=False, default=str)
    except Exception as exc:
        return json.dumps(
            {"error": f"The result could not be encoded: {exc}"},
            ensure_ascii=False,
            indent=indent,
        )
    if len(pretty) <= limit:
        return pretty
    if len(compact) <= limit:
        return compact
    return json.dumps(
        {"truncated": True, "preview": compact[:limit]},
        ensure_ascii=False,
        indent=indent,
    )

def _encoded_length(value):
    """The JSON length of one value, or ``None`` when it cannot be encoded."""
    try:
        return len(json.dumps(value, ensure_ascii=False, default=str))
    except Exception:
        return None


def _trim_overview_result(result, limit=_PROJECT_JSON_LIMIT):
    """Keep a large project overview valid JSON and inside the context.

    Actions come first because the agent usually needs to find an action
    before it needs a variable.  The totals and returned counts tell the
    model that the list is partial and that inspect can fetch one entry
    exactly.

    Each entry is encoded once.  The retained prefix is then chosen from those
    lengths, so trimming a large overview does not serialize nearly the same
    data once per binary-search step.
    """
    if not isinstance(result, dict):
        return result
    actions = result.get("actions")
    variables = result.get("variables")
    actions = actions if isinstance(actions, list) else []
    variables = variables if isinstance(variables, list) else []
    action_sizes = [_encoded_length(item) for item in actions]
    variable_sizes = [_encoded_length(item) for item in variables]
    if any(size is None for size in action_sizes + variable_sizes):
        return result

    base = dict(result)
    base["actions"] = []
    base["variables"] = []
    try:
        base_length = len(json.dumps(base, ensure_ascii=False, default=str))
    except Exception:
        return result

    def prefix_size(action_count, variable_count):
        size = base_length
        if action_count:
            size += sum(action_sizes[:action_count])
            size += 2 * (action_count - 1)
        if variable_count:
            size += sum(variable_sizes[:variable_count])
            size += 2 * (variable_count - 1)
        return size

    total_actions = len(actions)
    total_variables = len(variables)
    if prefix_size(total_actions, total_variables) <= limit:
        return result

    def candidate(action_count, variable_count):
        value = dict(result)
        value["actions"] = actions[:action_count]
        value["variables"] = variables[:variable_count]
        value["truncated"] = True
        value["total_actions"] = total_actions
        value["total_variables"] = total_variables
        value["returned_actions"] = action_count
        value["returned_variables"] = variable_count
        value["hint"] = (
            "The overview was cut to fit. Use inspect with kind=action and "
            "an id, or kind=variable and a path, to read one entry exactly.")
        return value

    template = candidate(0, 0)
    try:
        template_length = len(json.dumps(
            template, ensure_ascii=False, default=str))
    except Exception:
        return result

    # The template already contains the empty lists and every fixed field.
    # Adding an entry contributes its own encoding, a separator when it is
    # not the first entry in its list, and any extra digit in the count.
    # Actions are filled first: the old search only offered variables once the
    # whole action list fit, and the agent relies on that ordering.
    size = template_length
    action_count = 0
    while action_count < total_actions:
        extra = action_sizes[action_count]
        if action_count:
            extra += 2
        extra += len(str(action_count + 1)) - len(str(action_count))
        if size + extra > limit:
            break
        size += extra
        action_count += 1
    if action_count < total_actions:
        return candidate(action_count, 0)

    variable_count = 0
    while variable_count < total_variables:
        extra = variable_sizes[variable_count]
        if variable_count:
            extra += 2
        extra += len(str(variable_count + 1)) - len(str(variable_count))
        if size + extra > limit:
            break
        size += extra
        variable_count += 1
    return candidate(action_count, variable_count)


def _trim_tree_result(result, limit=_JSON_LIMIT):
    """Keep a DOM tree valid JSON when it would otherwise be cut mid-string.

    A 250-node tree is routinely larger than the general result limit.  The
    model can still use a partial tree, but a truncated JSON string is not
    useful, so drop whole nodes from the end and say how many were dropped.

    Each node is encoded once.  The size of a prefix is tracked while the
    prefix is assembled, instead of re-encoding the whole tree for every
    binary-search step.
    """
    if not isinstance(result, dict):
        return result
    try:
        text = json.dumps(result, ensure_ascii=False, default=str)
    except Exception:
        return result
    if len(text) <= limit:
        return result
    root = result.get("nodes")
    if not isinstance(root, dict):
        return result

    flat = []

    def walk(node, depth):
        if not isinstance(node, dict):
            return
        flat.append((node, depth))
        children = node.get("children")
        if isinstance(children, list):
            for child in children:
                walk(child, depth + 1)

    walk(root, 0)
    if len(flat) <= 1:
        return result

    node_sizes = []
    for node, _depth in flat:
        size = _encoded_length({
            key: value for key, value in node.items() if key != "children"})
        if size is None:
            return result
        node_sizes.append(size)

    def build(count):
        new_root = None
        stack = []
        for node, depth in flat[:count]:
            copy = {key: value for key, value in node.items()
                    if key != "children"}
            while stack and stack[-1][0] >= depth:
                stack.pop()
            if stack:
                parent = stack[-1][1]
                parent.setdefault("children", []).append(copy)
            else:
                new_root = copy
            stack.append((depth, copy))
        trimmed = dict(result)
        trimmed["nodes"] = new_root
        trimmed["truncated"] = True
        trimmed["returned_nodes"] = count
        trimmed["truncated_nodes"] = len(flat) - count
        return trimmed

    template = dict(result)
    template["nodes"] = None
    template["truncated"] = True
    template["returned_nodes"] = 0
    template["truncated_nodes"] = 0
    try:
        template_length = len(json.dumps(
            template, ensure_ascii=False, default=str)) - 4
    except Exception:
        return result

    # Build the size of the serialized tree as nodes are added.  Adding a
    # child grows its parent's encoding by the child's encoding plus the
    # ``"children"`` wrapper on the first child; that growth propagates to
    # every ancestor but is counted only once at the root.
    total_size = node_sizes[0]
    best_count = 1
    stack = [(flat[0][1], False)]
    for index in range(1, len(flat)):
        _node, depth = flat[index]
        while stack and stack[-1][0] >= depth:
            stack.pop()
        if stack:
            parent_depth, has_children = stack[-1]
            if has_children:
                total_size += 2 + node_sizes[index]
            else:
                total_size += 16 + node_sizes[index]
                stack[-1] = (parent_depth, True)
        else:
            total_size = node_sizes[index]
        stack.append((depth, False))
        count = index + 1
        size = template_length + total_size
        size += len(str(count)) - len(str(0))
        size += len(str(len(flat) - count)) - len(str(0))
        if size <= limit:
            best_count = count
    return build(best_count)

def _value_kind(value):
    from isoxya.variables import FileValue
    if is_secret(value):
        return "secret"
    if isinstance(value, FileValue):
        return "file"
    if isinstance(value, dict):
        return "dictionary"
    if isinstance(value, list):
        return "list"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "string"
    return "string"

def _child_count(value):
    if isinstance(value, (dict, list)):
        return len(value)
    return 0

def _project_name(window):
    getter = getattr(window, "project_name", None)
    if callable(getter):
        try:
            return str(getter() or "")
        except Exception:
            pass
    path = str(getattr(window, "state_file_path", "") or "")
    return os.path.basename(path).removesuffix(".isy")

def _project_locked(window):
    checker = getattr(window, "edits_locked", None)
    if callable(checker):
        try:
            return bool(checker())
        except Exception:
            pass
    return bool(getattr(window, "project_locked", False))

def _guard_writable(window, command_id="", pieces=()):
    if getattr(window, "is_running", False):
        raise ToolError("Stop the automation before using commands.")
    if not _project_locked(window):
        return

    # Mirror the command engine: a locked project still allows saving, copying
    # an action, and changing the lock itself.  Every other write waits until
    # the project is unlocked.
    if command_id in ("edit/save", "edit/copy_to_clipboard",
                      "subflows/switch_to", "subflows/switch_back"):
        return
    if command_id == "settings/set":
        keys = []
        for item in pieces:
            key = str(item).partition("=")[0].strip().lower()
            keys.append(key)
        if keys and all(key == "lock" for key in keys):
            return
    raise ToolError("This project is locked, so nothing was changed.")

def _written_action_settings(pieces):
    """The key=value settings in a command's raw argument list."""
    settings = {}
    for piece in pieces or ():
        key, separator, value = str(piece).partition("=")
        key = key.strip()
        if separator and key:
            settings[key] = value.strip()
    return settings


def _type_name(value):
    return str(getattr(value, "__name__", value))

def _option_labels(param):
    labels = param.option_labels
    if callable(labels):
        try:
            labels = labels()
        except Exception:
            labels = {}
    if not isinstance(labels, dict):
        return {}
    return {str(key): str(value) for key, value in labels.items()}

def _has_default_value(value):
    if isinstance(value, (list, dict)):
        return bool(value)
    return value not in (None, "")

def _spec_parameters(spec):
    params = []
    for param in spec.params_with_retry:
        try:
            options = action_registry.param_options(param)
        except Exception:
            options = []
        params.append({
            "key": param.key,
            "label": param.label,
            "argument": f"{param.key}=<value>",
            "type": getattr(param.type, "value", str(param.type)),
            "required": bool(param.required),
            "default": param.default,
            "project_default": param.project_default,
            "options": options,
            "options_from": param.options_from,
            "option_labels": _option_labels(param),
            "empty_label": param.empty_label,
            "placeholder": param.placeholder,
            "help": param.help,
            "section": param.section,
            "advanced": bool(param.advanced),
            "danger": bool(param.danger),
            "visible_when": param.visible_when,
            "accepts": [_type_name(item) for item in param.accepts],
            "allow_variable": bool(param.allows_variable),
            "ref_prefix": param.ref_prefix,
        })
    return params

def _parameter_groups(params):
    """Split schema parameters into the three useful authoring groups.

    A required setting with a catalog or project default may be left out and
    the default is used.  A setting without either must be supplied when the
    action is added.  Settings marked optional in the catalog may always be
    left out.
    """
    groups = {"required": [], "defaulted": [], "optional": []}
    for param in params:
        key = str(param.get("key") or "")
        if not param.get("required"):
            groups["optional"].append(key)
        elif (_has_default_value(param.get("default"))
              or param.get("project_default")):
            groups["defaulted"].append(key)
        else:
            groups["required"].append(key)
    return groups

def _first_placeholder(value):
    """One concrete value from a placeholder that lists alternatives."""
    text = str(value).replace("\n", " ").strip()
    for separator in ("  |  ", " | ", ", or ", " or "):
        if separator not in text:
            continue
        choices = [part.strip() for part in text.split(separator)
                   if part.strip()]
        if not choices:
            return text
        # Prefer a self-contained literal over an @variable when one is offered.
        chosen = next((part for part in choices if not part.startswith("@")),
                      choices[0])
        if separator in (", or ", " or "):
            chosen = chosen.rstrip(",").strip()
        if separator == ", or " and "," in chosen and not any(
                character in chosen for character in "([{"):
            chosen = chosen.split(",", 1)[0].strip()
        return chosen
    return text


def _example_value(param):
    value = param.get("placeholder")
    if value in (None, ""):
        value = param.get("default")
    options = param.get("options") or []
    if value in (None, "") and options:
        value = options[0]
    if value in (None, ""):
        value = "<value>"
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False)
    return _first_placeholder(value)

def _argument_examples(spec, command_id, params, groups, action_id=None):
    """Concrete argument arrays shaped from the live action registry."""
    by_key = {str(param.get("key") or ""): param for param in params}
    if command_id in ("actions/add", "actions/execute"):
        arguments = [spec.name]
        for key in groups["required"]:
            paramet = by_key.get(key, {"key": key})
            arguments.append(f"{key}={_example_value(paramet)}")
        return [arguments]

    # Editing only needs the settings that should change.  Show one valid
    # setting so the model has a complete, correctly shaped example.
    example_key = ""
    for group_name in ("required", "defaulted", "optional"):
        if groups[group_name]:
            example_key = groups[group_name][0]
            break
    if not example_key and params:
        example_key = str(params[0].get("key") or "")
    if not example_key:
        return []
    paramet = by_key.get(example_key, {"key": example_key})
    return [[action_id or "<action id>",
             f"{example_key}={_example_value(paramet)}"]]
