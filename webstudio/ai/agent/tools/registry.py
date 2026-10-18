# -*- coding: utf-8 -*-
"""The tool registry: specs, preparation and execution."""

from webstudio.app.session import command_target
from webstudio.command_engine.engine import carry_out
from webstudio.command_engine.language import CommandError
from webstudio.secrets import redact_value
from webstudio.ai.agent.tools.common import (
    _BROWSER_TOOL_NAMES, _THOUGHT_LIMIT, ToolError, _json_result,
)
from webstudio.ai.agent.tools.actions import _action_catalog
from webstudio.ai.agent.tools.browser import (
    _execute_browser, _prepare_browser,
)
from webstudio.ai.agent.tools.commands import (
    _command_help, _execute_command_batch, _prepare_run_command,
)
from webstudio.ai.agent.tools.interaction import _prepare_ask_user
from webstudio.ai.agent.tools.journal import _execution_journal
from webstudio.ai.agent.tools.project import (
    _get_action, _get_subflow, _get_subflow_documentation, _get_variable,
    _list_subflows, _project_overview, _read_project_path, _search_project,
)
from webstudio.ai.agent.tools.run import _execute_test_run, _prepare_test_run
from webstudio.ai.agent.tools.common import _trim_overview_result

def prepare_tool(window, name, arguments, browser_anchor=None):
    """Validate a tool call before any approval or project change."""
    if not isinstance(arguments, dict):
        arguments = {}
    if "_raw" in arguments:
        raise ToolError(
            "The tool arguments were not a JSON object. Call the tool again "
            "with an object such as {\"path\": \"name\"}.")
    if name in _BROWSER_TOOL_NAMES:
        return _prepare_browser(window, name, arguments, browser_anchor)
    if name == "thought":
        text = str(arguments.get("text") or "").strip()
        if not text:
            raise ToolError("The thought text is required.")
        if len(text) > _THOUGHT_LIMIT:
            raise ToolError(
                "A thought can be at most %d characters." % _THOUGHT_LIMIT)
        return {
            "tool": name,
            "kind": "thought",
            "summary": text,
            "detail": "",
            "arguments": {"text": text},
        }
    if name == "project_overview":
        return {"tool": name, "kind": "read",
                "summary": "Project overview", "arguments": arguments}
    if name == "get_execution_journal":
        return {"tool": name, "kind": "read",
                "summary": "Execution journal", "arguments": arguments}
    if name == "get_action":
        if not str(arguments.get("id") or "").strip():
            raise ToolError("The action id is required.")
        return {"tool": name, "kind": "read",
                "summary": f"Action {arguments.get('id')}",
                "arguments": arguments}
    if name == "search_project":
        query = str(arguments.get("query") or arguments.get("text")
                    or arguments.get("term") or "").strip()
        if not query:
            raise ToolError("The search query is required.")
        return {"tool": name, "kind": "read",
                "summary": f"Search project for {query}",
                "arguments": arguments}
    if name == "get_subflow":
        reference = str(arguments.get("id") or arguments.get("name")
                        or "").strip()
        if not reference:
            raise ToolError("The subflow id or name is required.")
        return {"tool": name, "kind": "read",
                "summary": f"Subflow {reference}", "arguments": arguments}
    if name == "list_subflows":
        return {"tool": name, "kind": "read",
                "summary": "Installed subflows", "arguments": arguments}
    if name == "get_subflow_documentation":
        reference = str(arguments.get("id") or arguments.get("name")
                        or arguments.get("subflow") or "").strip()
        if not reference:
            raise ToolError("The subflow id or name is required.")
        return {
            "tool": name, "kind": "read",
            "summary": f"Subflow documentation {reference}",
            "arguments": arguments,
        }
    if name == "get_variable":
        path = str(arguments.get("path") or arguments.get("name") or "").strip()
        if not path:
            raise ToolError("The variable path is required.")
        return {"tool": name, "kind": "read",
                "summary": f"Variable {path}", "arguments": arguments}
    if name == "read_project_file":
        path = str(arguments.get("path") or "").strip()
        if not path:
            raise ToolError("The variable path is required.")
        return {"tool": name, "kind": "read",
                "summary": f"File or folder {path}", "arguments": arguments}
    if name == "get_action_catalog":
        action_name = str(arguments.get("name") or "").strip()
        return {
            "tool": name,
            "kind": "read",
            "summary": (f"Action schema {action_name}" if action_name
                        else "Action catalog"),
            "arguments": arguments,
        }
    if name == "get_command_help":
        command_id = str(arguments.get("id") or "").strip()
        action_ref = str(arguments.get("action") or "").strip()
        summary = f"Command help {command_id}" if command_id else "Command help"
        if action_ref:
            summary += f" for {action_ref}"
        return {
            "tool": name,
            "kind": "read",
            "summary": summary,
            "arguments": arguments,
        }
    if name == "ask_user":
        return _prepare_ask_user(arguments)
    if name == "run_command":
        return _prepare_run_command(window, arguments)
    if name == "test_run":
        return _prepare_test_run(window, arguments)
    raise ToolError(f"There is no tool called \"{name}\".")

def _execute_tool_impl(window, prepared):
    """Carry out a prepared tool.  Write tools must be approved first."""
    name = str(prepared.get("tool") or "")
    arguments = prepared.get("arguments")
    if not isinstance(arguments, dict):
        arguments = {}

    if prepared.get("kind") == "question":
        return {
            "ok": False,
            "content": "The user has to answer this question in the chat.",
        }

    if prepared.get("kind") == "browser_gate":
        return {
            "ok": False,
            "content": "The browser needs the user's answer first.",
        }

    if prepared.get("kind") == "thought":
        return {"ok": True, "content": "Noted."}

    if name in _BROWSER_TOOL_NAMES:
        return _execute_browser(window, prepared)

    if name == "test_run":
        return _execute_test_run(window, prepared)

    if prepared.get("kind") == "write":
        batch = prepared.get("commands")
        if isinstance(batch, list) and batch:
            return _execute_command_batch(window, batch)
        try:
            message = carry_out(command_target(window), prepared["line"])
        except CommandError as exc:
            return {"ok": False, "content": str(exc)}
        return {"ok": True, "content": message or "Done."}

    try:
        if name == "project_overview":
            result = _trim_overview_result(_project_overview(window))
        elif name == "get_execution_journal":
            result = _execution_journal(window, arguments)
        elif name == "get_action":
            result = _get_action(window, arguments)
        elif name == "search_project":
            result = _search_project(window, arguments)
        elif name == "get_subflow":
            result = _get_subflow(window, arguments)
        elif name == "list_subflows":
            result = _list_subflows(window)
        elif name == "get_subflow_documentation":
            result = _get_subflow_documentation(window, arguments)
        elif name == "get_variable":
            result = _get_variable(window, arguments)
        elif name == "read_project_file":
            result = _read_project_path(window, arguments)
        elif name == "get_action_catalog":
            result = _action_catalog(arguments)
        elif name == "get_command_help":
            result = _command_help(window, arguments)
        else:
            raise ToolError(f"There is no tool called \"{name}\".")
    except ToolError as exc:
        return {"ok": False, "content": str(exc)}
    return {"ok": True, "content": _json_result(result)}


def execute_tool(window, prepared):
    """Carry out a tool and redact every value that leaves it."""
    return redact_value(_execute_tool_impl(window, prepared))

