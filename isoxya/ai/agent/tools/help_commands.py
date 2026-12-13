# -*- coding: utf-8 -*-
"""Command and action help rendering for the AI read tool."""

from isoxya.actions import registry as action_registry
from isoxya.ai.agent.tools.actions import _action_help, _canonical_intent
from isoxya.ai.agent.tools.common import (
    AGENT_COMMAND_IDS, _AGENT_COMMAND_SET, ToolError, _internal_command_id,
    _public_command_id, _public_command_line,
)
from isoxya.command_engine.definitions import find_command
from isoxya.command_engine.help import command_help
from isoxya.command_engine.language import canonical_action_name


def _action_not_command_help(window, action_name):
    """Explain an action name passed as a help id, with both usable lines."""
    spec = action_registry.get_spec(action_name)
    if spec is None:
        return None
    is_block = bool(spec.block_role) or spec.kind == "block"
    source_command = "actions/add" if is_block else "actions/execute"
    action_help = _action_help(window, source_command, spec.name)
    examples = action_help.get("argument_examples") or []
    action_help = dict(action_help)
    # Render one precise example below instead of the generic one here.
    action_help["run_command_examples"] = []
    result = {
        "action_not_command": True,
        "name": spec.name,
        "summary": spec.summary,
        "action_help": action_help,
    }
    if examples:
        if not is_block:
            result["execute_command"] = _public_command_line(
                "actions/execute", examples[0])
        if "actions/add" in _AGENT_COMMAND_SET:
            result["add_command"] = _public_command_line(
                "actions/add", examples[0])
    if is_block:
        if "actions/add" in _AGENT_COMMAND_SET:
            result["note"] = (
                "This is a block action, so it cannot run by itself. Add it "
                "with actions\\add, then put its child actions inside it.")
        else:
            result["note"] = (
                "This is a block action; it cannot run by itself and agent "
                "mode cannot add it. Ask the user to build it in the project.")
    else:
        result["note"] = (
            "Use one of the full command lines above, not the bare action "
            "name. As an action, it is never a command by itself.")
    return result


def _command_help(window, arguments):
    raw_id = str(arguments.get("id") or "").strip()
    command_id = _internal_command_id(raw_id)
    action_ref = str(arguments.get("action") or "").strip()
    if action_ref and not command_id:
        raise ToolError(
            "The action argument is used with actions\\add, "
            "actions\\execute, or actions\\edit. Also pass id=\"actions\\add\", "
            "id=\"actions\\execute\", or id=\"actions\\edit\".")
    if command_id:
        command = find_command(command_id)
        if command is None or command_id not in _AGENT_COMMAND_SET:
            # A common mistake is to pass an action name (Wait, Open_URL) as
            # the command id.  Answer with the action's settings and both
            # full command lines instead of a bare "no such command" error.
            candidate = canonical_action_name(raw_id)
            if action_registry.get_spec(candidate) is None:
                candidate = canonical_action_name(_canonical_intent(raw_id))
            action_result = _action_not_command_help(window, candidate)
            if action_result is not None:
                return action_result
            import difflib
            suggested = difflib.get_close_matches(
                _public_command_id(command_id),
                [_public_command_id(item) for item in AGENT_COMMAND_IDS],
                n=2, cutoff=0.5)
            hint = (
                " Did you mean %s?" % " or ".join(suggested)
                if suggested else "")
            raise ToolError(
                f"There is no agent command called "
                f"\"{raw_id or command_id}\".{hint} "
                f"To look up an action, use help query=<words> or help "
                f"id=actions\\execute action=<action name>.")
        result = command_help(command)
        result["id"] = _public_command_id(command_id)
        action_help = None
        example_line = ""
        if action_ref:
            action_help = _action_help(window, command_id, action_ref)
            examples = action_help.get("argument_examples") or []
            if examples:
                result["example_arguments"] = examples[0]
                example_line = _public_command_line(command_id, examples[0])
                result["example_command"] = example_line
                result["run_command_call"] = {
                    "tool": "run_command",
                    "arguments": {"commands": [example_line]},
                }
        if command_id in ("actions/add", "actions/execute"):
            verb = command_id.partition("/")[2]
            action_name = str((action_help or {}).get("name") or "Open_URL")
            example = example_line or (
                f"actions\\{verb}\\Open_URL\\url=https://example.com")
            result["argument_rule"] = (
                "Write the command as a command-palette line, for example "
                f"{example}. The part after actions\\{verb} is the action "
                "name by itself; settings follow as key=value. Do not write "
                f"action={action_name}.")
        elif command_id == "actions/edit":
            example = example_line or "actions\\edit\\<id>\\setting=value"
            result["argument_rule"] = (
                "Write the command as a command-palette line, for example "
                f"{example}. The part after actions\\edit is the action id "
                "by itself; settings follow as key=value. Do not write "
                "action=<id>.")
        if command_id in (
                "actions/add", "actions/execute", "actions/edit"
        ) and not action_ref:
            result["action_help_hint"] = (
                "Pass a command id in id and an action name in action=: "
                "id=actions\\execute with action=<action name> runs it now, "
                "id=actions\\add with action=<action name> saves it, and "
                "id=actions\\edit with action=<action id> edits it. An "
                "action name in id is explained, not run.")
        if (command_id == "actions/add" and action_help is not None
                and examples):
            # Adding only saves a card.  Give the model the matching execute
            # line in the same help call so navigation does not turn into a
            # saved action that never runs.
            result["run_now_command"] = _public_command_line(
                "actions/execute", examples[0])
            result["run_now_note"] = (
                "actions\\add saves the action but does not run it. To do it "
                "now, run the Run now line, which uses actions\\execute and "
                "does not save a card.")
        if action_help is not None:
            # Keep the bulky detail after the small, actionable fields so a
            # truncated result still contains the exact call.
            result["action_help"] = action_help
        return result

    result = []
    for command_id in AGENT_COMMAND_IDS:
        command = find_command(command_id)
        if command is None:
            continue
        result.append({
            "id": _public_command_id(command_id),
            "name": command["name"],
            "syntax": command["syntax"],
            "summary": command["summary"],
            "supports_action_help": command_id in (
                "actions/add", "actions/execute", "actions/edit"),
        })
    return {
        "commands": result,
        "hint": (
            "Actions\\execute runs one transient action and does not save "
            "a card. actions\\add only saves a card; it does not run it. "
            "Quick start: navigate now with "
            "actions\\execute\\Open_URL\\url=<url>; save it with "
            "actions\\add\\Open_URL\\url=<url>; read the page with "
            "browser_read op=url. run\\action and run\\document verify saved "
            "work. For actions\\add, actions\\execute, or actions\\edit, call "
            "help with id and action=<action name or id> to get the exact "
            "settings plus a ready-to-run command."),
    }
