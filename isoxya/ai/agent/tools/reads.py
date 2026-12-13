# -*- coding: utf-8 -*-
"""The compact read tools: project, inspect, help, and run_log."""

from isoxya.ai.agent.tools.actions import (
    _action_help, _canonical_intent, _compact_catalog, _nearest_actions,
)
from isoxya.ai.agent.tools.common import (
    ToolError, _json_result, _trim_overview_result,
)
from isoxya.ai.agent.tools.journal import _execution_journal
from isoxya.ai.agent.tools.project import (
    _get_action, _get_subflow, _get_subflow_documentation, _get_variable,
    _list_subflows, _project_overview, _read_project_path, _search_project,
)


def _prepare_project(arguments):
    op = str(arguments.get("op") or "overview").strip().lower()
    if op not in ("overview", "search"):
        raise ToolError("project op must be overview or search.")
    if op == "search":
        query = str(
            arguments.get("query") or arguments.get("text") or "").strip()
        if not query:
            raise ToolError("project search needs a query.")
        summary = f"Search project for {query}"
    else:
        summary = "Project overview"
    return {
        "tool": "project",
        "kind": "read",
        "summary": summary,
        "arguments": dict(arguments, op=op),
    }


def _execute_project(window, prepared):
    arguments = prepared.get("arguments") or {}
    if str(arguments.get("op") or "overview") == "search":
        return _search_project(window, arguments)
    return _trim_overview_result(_project_overview(window))


def _prepare_inspect(arguments):
    kind = str(arguments.get("kind") or "").strip().lower()
    if kind not in ("action", "variable", "file", "subflow"):
        raise ToolError(
            "inspect kind must be action, variable, file, or subflow.")
    reference = str(
        arguments.get("id") or arguments.get("path")
        or arguments.get("name") or "").strip()
    op = str(arguments.get("op") or "").strip().lower()
    if kind == "subflow":
        if op not in ("", "list", "tree", "documentation"):
            raise ToolError(
                "inspect subflow op must be list, tree, or documentation.")
        if op != "list" and not reference:
            raise ToolError("inspect subflow needs an id or name.")
        summary = (
            "Project subflows" if op == "list" or not reference
            else f"Subflow {reference}")
    else:
        if not reference:
            raise ToolError(f"inspect {kind} needs an id or path.")
        summary = f"{kind.title()} {reference}"
    return {
        "tool": "inspect",
        "kind": "read",
        "summary": summary,
        "arguments": dict(arguments, kind=kind, op=op),
    }


def _execute_inspect(window, prepared):
    arguments = prepared.get("arguments") or {}
    kind = str(arguments.get("kind") or "")
    reference = str(
        arguments.get("id") or arguments.get("path")
        or arguments.get("name") or "").strip()
    if kind == "action":
        return _get_action(window, {"id": reference})
    if kind == "variable":
        return _get_variable(window, {"path": reference})
    if kind == "file":
        return _read_project_path(window, {"path": reference})
    if kind == "subflow":
        op = str(arguments.get("op") or "").strip().lower()
        if op == "tree":
            return _get_subflow(window, {"id": reference})
        if op in ("", "documentation") and reference:
            return _get_subflow_documentation(window, {"id": reference})
        return _list_subflows(window)
    raise ToolError(f"There is no inspect kind called \"{kind}\".")


def _prepare_help(arguments):
    command_id = str(arguments.get("id") or "").strip()
    action_ref = str(
        arguments.get("action") or arguments.get("name") or "").strip()
    query = str(arguments.get("query") or "").strip()
    group = str(arguments.get("group") or "").strip()
    if command_id:
        summary = f"Command help {command_id}"
        if action_ref:
            summary += f" for {action_ref}"
    elif query or group:
        summary = "Action catalog"
        if query:
            summary += f' query "{query}"'
        if group:
            summary += f' group "{group}"'
    else:
        summary = "Command help"
    return {
        "tool": "help",
        "kind": "read",
        "summary": summary,
        "arguments": dict(
            arguments, action=action_ref, query=query, group=group),
    }


def _wants_advanced(arguments):
    value = arguments.get("advanced")
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _execute_help(window, arguments):
    command_id = str(arguments.get("id") or "").strip()
    action_ref = str(
        arguments.get("action") or arguments.get("name") or "").strip()
    query = str(arguments.get("query") or "").strip()
    group = str(arguments.get("group") or "").strip()
    include_advanced = _wants_advanced(arguments)
    if command_id:
        from isoxya.ai.agent.tools.help_commands import _command_help
        result = _command_help(
            window, {"id": command_id, "action": action_ref})
        if action_ref or result.get("action_not_command"):
            result["include_advanced"] = include_advanced
        return result
    if query or group:
        result = _compact_catalog(query=query, group=group)
        if query and result.get("total") == 0:
            canonical = _canonical_intent(query)
            if canonical.lower() != query.lower():
                retry = _compact_catalog(query=canonical, group=group)
                if retry.get("total"):
                    retry["query"] = query
                    retry["matched_query"] = canonical
                    retry["note"] = (
                        f'No direct matches for "{query}"; showing matches '
                        f'for "{canonical}".')
                    result = retry
        if query and result.get("total") == 0:
            suggestions = _nearest_actions(query)
            if suggestions:
                result["suggestions"] = suggestions
        return result
    if action_ref:
        result = _action_help(window, "actions/add", action_ref)
        result["command_id"] = "actions\\add"
        result["include_advanced"] = include_advanced
        result["hint"] = (
            "Pass id=\"actions\\execute\" for a transient run, or "
            "id=\"actions\\edit\" with action=<action id> to edit a saved "
            "action.")
        return result
    from isoxya.ai.agent.tools.help_commands import _command_help
    result = _command_help(window, {})
    for item in result.get("commands") or []:
        item.setdefault(
            "group", str(item.get("id") or "").partition("\\")[0])
    return result


def _short_help_text(value, limit=180):
    """One line of help text, kept short enough to scan."""
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[:limit - 1].rstrip() + "…"


def _help_param_line(key, param, detailed=True):
    """One setting line without the full registry schema."""
    param = param if isinstance(param, dict) else {}
    bits = [str(param.get("type") or "text")]
    if param.get("danger"):
        bits.append("danger")
    options = [
        str(item) for item in (param.get("options") or [])
        if str(item)
    ]
    if options:
        shown = ", ".join(options[:8])
        if len(options) > 8:
            shown += ", ..."
        bits.append("options: " + shown)
    default = param.get("default")
    if default not in (None, ""):
        bits.append("default: " + str(default))
    # Required settings need their explanation.  A defaulted or optional
    # setting with a closed option list is already self-describing.
    if detailed or not options:
        help_text = _short_help_text(
            param.get("help"), 180 if detailed else 100)
        if help_text:
            bits.append(help_text)
    return f"  {key}: " + "; ".join(bits)


def _help_action_lines(action, include_advanced=False):
    """The action settings that matter, without UI metadata or retries."""
    action = action if isinstance(action, dict) else {}
    name = str(action.get("name") or "")
    summary = _short_help_text(action.get("summary"), 240)
    lines = [f"Action: {name}" + (f" — {summary}" if summary else "")]
    action_id = str(action.get("action_id") or "")
    if action_id:
        lines.append(f"ID: {action_id}")
    params = {
        str(param.get("key") or ""): param
        for param in action.get("parameters") or []
        if isinstance(param, dict) and param.get("key")
    }
    current = action.get("current_settings")
    if isinstance(current, dict) and current:
        keys = [key for key in params if key in current]
        if keys:
            lines.append("Current settings:")
            for key in keys:
                value = _short_help_text(current[key], 200)
                lines.append(f"  {key}: {value}")
    shown_any = False
    for group_key, label in (
            ("required_settings", "Required settings"),
            ("defaulted_settings", "Defaulted settings"),
            ("optional_settings", "Optional settings")):
        keys = [str(key) for key in action.get(group_key) or []]
        keys = [
            key for key in keys
            if include_advanced
            or not (params.get(key) or {}).get("advanced")
        ]
        if not keys:
            continue
        shown_any = True
        lines.append(label + ":")
        detailed = group_key == "required_settings"
        for key in keys:
            lines.append(
                _help_param_line(key, params.get(key) or {}, detailed))
    placement = action.get("placement_settings") or []
    if placement:
        keys = [
            str(item.get("key") or "")
            for item in placement
            if isinstance(item, dict) and item.get("key")
        ]
        if keys:
            lines.append("Placement (optional): " + ", ".join(keys))
    examples = action.get("run_command_examples") or []
    if examples:
        lines.append("Example command:")
        lines.append("  " + str(examples[0]))
    rule = _short_help_text(action.get("edit_rule"), 240)
    if rule:
        lines.append(rule)
    note = _short_help_text(action.get("note"), 300)
    if note:
        lines.append(note)
    if shown_any and not action.get("current_settings"):
        lines.append(
            "Required settings must be passed; defaulted and optional "
            "settings may be omitted.")
    if (not include_advanced
            and any((param or {}).get("advanced")
                    for param in params.values())):
        lines.append("Advanced settings are omitted.")
    return lines


def _help_command_header(result):
    command_id = str(result.get("id") or "")
    name = str(result.get("name") or "")
    summary = _short_help_text(result.get("summary"), 240)
    lines = []
    if command_id:
        lines.append(
            f"Command: {command_id}" + (f" — {name}" if name else ""))
    if summary:
        lines.append(summary)
    syntax = str(result.get("syntax") or "")
    if syntax:
        lines.append(f"Syntax: {syntax}")
    return lines


def _help_step_lines(result):
    steps = result.get("steps") or []
    if not steps:
        return []
    lines = ["Steps:"]
    for index, step in enumerate(steps, 1):
        step = step if isinstance(step, dict) else {}
        label = str(step.get("label") or step.get("key") or "argument")
        if step.get("dynamic"):
            try:
                at_least = int(step.get("at_least") or 0)
            except (TypeError, ValueError):
                at_least = 0
            suffix = ("one or more key=value settings" if at_least > 0
                      else "optional key=value settings")
        elif step.get("required"):
            suffix = "required"
        else:
            suffix = "optional"
        lines.append(f"  {index}. {label} ({suffix})")
    return lines


def _help_command_list(result):
    commands = result.get("commands") or []
    lines = ["Agent commands:"]
    for item in commands:
        item = item if isinstance(item, dict) else {}
        command_id = str(item.get("id") or "")
        name = str(item.get("name") or "")
        marker = " *" if item.get("supports_action_help") else ""
        lines.append(f"  {command_id} — {name}{marker}")
    lines.extend([
        "",
        "Call help with id=<command> for syntax and ordered steps. To get "
        "settings, pass a command id in id (actions\\execute to run now or "
        "actions\\add to save) and the action name in action=. An action "
        "name in id is explained, never run. * also accepts action=.",
    ])
    hint = _short_help_text(result.get("hint"), 400)
    if hint:
        lines.append(hint)
    return "\n".join(lines)


def _help_catalog(result):
    """Render a compact action-catalog result for discovery."""
    result = result if isinstance(result, dict) else {}
    actions = result.get("actions") or []
    query = str(result.get("query") or "")
    group = str(result.get("group") or "")
    try:
        total = int(result.get("total") or 0)
    except (TypeError, ValueError):
        total = 0
    label = "Action catalog"
    if query:
        label += f': query "{query}"'
    if group:
        label += f': group "{group}"'
    label += f" ({total} match{'es' if total != 1 else ''})"
    lines = [label]
    note = _short_help_text(result.get("note"), 240)
    if note:
        lines.append(note)
    if not actions:
        lines.append("  No action names matched.")
        suggestions = result.get("suggestions") or []
        if suggestions:
            lines.append(
                "  Did you mean %s?" % " or ".join(suggestions))
        lines.extend([
            "",
            "Try different words, or use group=<group> to browse one group.",
        ])
        return "\n".join(lines)
    shown = 0
    for item in actions:
        item = item if isinstance(item, dict) else {}
        name = str(item.get("name") or "")
        group_name = str(item.get("group") or "")
        summary = _short_help_text(item.get("summary"), 80)
        line = f"  {name}" + (f" [{group_name}]" if group_name else "")
        if summary:
            line += f" — {summary}"
        if len("\n".join(lines + [line])) > 1300 and shown:
            break
        lines.append(line)
        shown += 1
    omitted = max(0, total - shown)
    if omitted:
        lines.append(
            f"  ... {omitted} more; narrow the query or group to see them.")
    lines.extend([
        "",
        "Call help with id=actions\\execute (run now) or id=actions\\add "
        "(save) and action=<name> for exact settings and one ready-to-run "
        "command.",
    ])
    return "\n".join(lines)


def _help_action_not_command(result):
    """Render an action name that was passed where a command id was expected."""
    result = result if isinstance(result, dict) else {}
    action = result.get("action_help")
    action = action if isinstance(action, dict) else {}
    name = str(result.get("name") or action.get("name") or "This")
    lines = [
        f"{name} is an action name, not a command.",
        "Use a full command line; a bare action name cannot run.",
        "",
    ]
    lines.extend(
        _help_action_lines(
            action, include_advanced=bool(result.get("include_advanced"))))
    execute_line = str(result.get("execute_command") or "")
    add_line = str(result.get("add_command") or "")
    if execute_line:
        lines.extend([
            "", f"Run it now (does not save): {execute_line}"
        ])
    if add_line:
        lines.extend([
            "", f"Save it (does not run): {add_line}"
        ])
    note = _short_help_text(result.get("note"), 320)
    if note:
        lines.extend(["", note])
    return "\n".join(lines)


def _render_help(result):
    """Render help as compact text rather than a nested JSON schema.

    The model needs the syntax, the settings that change behavior, and one
    example.  It does not need acceptance tuples, option labels, retry
    defaults, or the full command-step metadata.
    """
    result = result if isinstance(result, dict) else {}
    include_advanced = bool(result.get("include_advanced"))
    if result.get("action_not_command"):
        return _help_action_not_command(result)
    if isinstance(result.get("commands"), list):
        return _help_command_list(result)
    if isinstance(result.get("actions"), list):
        return _help_catalog(result)

    action = result.get("action_help")
    if isinstance(action, dict):
        lines = _help_command_header(result)
        lines.append("")
        lines.extend(
            _help_action_lines(action, include_advanced=include_advanced))
        rule = _short_help_text(result.get("argument_rule"), 320)
        if rule:
            lines.extend(["", rule])
        run_now = _short_help_text(result.get("run_now_command"), 240)
        if run_now:
            lines.extend(["", f"Run now (does not save): {run_now}"])
        run_note = _short_help_text(result.get("run_now_note"), 300)
        if run_note:
            lines.append(run_note)
        return "\n".join(lines)

    if (isinstance(result.get("parameters"), list)
            or result.get("required_settings") is not None):
        lines = []
        command_id = str(result.get("command_id") or "")
        if command_id:
            lines.append(f"Use with: {command_id}")
        lines.extend(
            _help_action_lines(result, include_advanced=include_advanced))
        hint = _short_help_text(result.get("hint"), 300)
        if hint:
            lines.extend(["", hint])
        return "\n".join(lines)

    # A command with no ordered steps still has a header and syntax.  Rendering
    # it as JSON would escape ``edit\undo`` into ``edit\\undo`` in the text the
    # model reads, and the model then copies the double backslash into its
    # next call.  Keep every command in the same plain-text shape.
    if result.get("steps") or result.get("id"):
        lines = _help_command_header(result)
        lines.extend(_help_step_lines(result))
        rule = _short_help_text(result.get("argument_rule"), 360)
        if rule:
            lines.extend(["", rule])
        hint = _short_help_text(result.get("action_help_hint"), 300)
        if hint:
            lines.extend(["", hint])
        return "\n".join(lines)

    return _json_result(result)


def _prepare_run_log(arguments):
    return {
        "tool": "run_log",
        "kind": "read",
        "summary": "Execution journal",
        "arguments": arguments,
    }


def _execute_run_log(window, arguments):
    return _execution_journal(window, arguments)
