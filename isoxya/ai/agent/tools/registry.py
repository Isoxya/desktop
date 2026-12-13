# -*- coding: utf-8 -*-
"""The tool registry: specs, preparation and execution."""

import json

from isoxya.app.session import command_target
from isoxya.command_engine.engine import carry_out
from isoxya.command_engine.language import CommandError
from isoxya.secrets import redact_value
from isoxya.ai.errors import coerce_tool_result
from isoxya.ai.agent.tools.common import _THOUGHT_LIMIT, ToolError, _json_result
from isoxya.ai.agent.tools import browser_read, reads
from isoxya.ai.agent.tools.commands import (
    _execute_command_batch, _prepare_run_command,
)
from isoxya.ai.agent.tools.interaction import _prepare_ask_user
from isoxya.ai.agent.tools.plan import (
    _execute_update_plan, _prepare_update_plan,
)


def _decoded_raw_arguments(raw):
    """Unwrap a JSON string, including a double-encoded tool call."""
    value = raw
    for _attempt in range(4):
        if not isinstance(value, str):
            break
        try:
            value = json.loads(value)
        except (json.JSONDecodeError, ValueError):
            return None
    return value if isinstance(value, dict) else None


def prepare_tool(window, name, arguments, browser_anchor=None):
    """Validate a tool call before any approval or project change."""
    if not isinstance(arguments, dict):
        arguments = {}
    for _attempt in range(4):
        if "_raw" not in arguments:
            break
        decoded = _decoded_raw_arguments(arguments.get("_raw"))
        if decoded is None:
            break
        arguments = decoded
    if "_raw" in arguments:
        if name == "update_plan":
            raise ToolError(
                "update_plan arguments were sent as a string, not a JSON "
                "object. Pass a flat object with goal at the top level: "
                '{"goal": "...", "steps": [{"text": "...", "status": '
                '"in_progress"}], "next_step": "...", "decisions": ["..."], '
                '"context": ["..."]}. Do not wrap the fields under a "plan" '
                "key and do not stringify the object.")
        raise ToolError(
            "The arguments for %s were sent as a string, not a JSON object. "
            "Call the tool again with the parameter names at the top level, "
            "not wrapped in a string." % (name or "this tool"))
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
    if name == "update_plan":
        return _prepare_update_plan(arguments)
    if name == "project":
        return reads._prepare_project(arguments)
    if name == "inspect":
        return reads._prepare_inspect(arguments)
    if name == "help":
        return reads._prepare_help(arguments)
    if name == "run_log":
        return reads._prepare_run_log(arguments)
    if name == "browser_read":
        return browser_read._prepare_browser_read(
            window, arguments, browser_anchor)
    if name == "ask_user":
        return _prepare_ask_user(arguments)
    if name == "run_command":
        return _prepare_run_command(window, arguments)
    raise ToolError(f"There is no tool called \"{name}\".")


def _execute_run_command(window, prepared):
    """Run a prepared command line or batch."""
    if prepared.get("kind") == "do" or isinstance(
            prepared.get("commands"), list):
        return _execute_command_batch(window, prepared.get("commands") or [])
    try:
        message = carry_out(command_target(window), prepared["line"])
    except CommandError as exc:
        return {"ok": False, "content": str(exc)}
    return {"ok": True, "content": str(message) or "Done."}


def _execute_tool_impl(window, prepared):
    """Carry out a prepared tool. Write tools must be approved first."""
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

    if name == "update_plan":
        return _execute_update_plan(prepared)

    if name == "browser_read":
        return browser_read._execute_browser_read(window, prepared)

    if name == "run_command":
        return _execute_run_command(window, prepared)

    try:
        if name == "project":
            result = reads._execute_project(window, prepared)
        elif name == "inspect":
            result = reads._execute_inspect(window, prepared)
        elif name == "help":
            result = reads._execute_help(window, arguments)
            return {"ok": True, "content": reads._render_help(result)}
        elif name == "run_log":
            result = reads._execute_run_log(window, arguments)
        else:
            raise ToolError(f"There is no tool called \"{name}\".")
    except ToolError as exc:
        return {"ok": False, "content": str(exc)}
    return {"ok": True, "content": _json_result(result)}


def execute_tool(window, prepared):
    """Carry out a tool and return a redacted typed result."""
    result = redact_value(_execute_tool_impl(window, prepared))
    typed = coerce_tool_result(result)
    return coerce_tool_result({
        **typed.as_dict(),
        "redacted": True,
    })
