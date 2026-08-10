# -*- coding: utf-8 -*-
"""Parsing, validating and running project commands for the agent."""

from webstudio.app.session import command_target
from webstudio.actions.tree import (
    ActionTreeError, action_path, action_placement_target, split_action_placement,
)
from webstudio.command_engine.batch import command_batch
from webstudio.command_engine.builders import (
    action_with_settings, setting_keys,
)
from webstudio.command_engine.checks.actions import check_action_settings
from webstudio.command_engine.definitions import (
    ACTION_PLACEMENT_KEYS, PLACEMENT_LABELS, find_command,
)
from webstudio.command_engine.engine import carry_out, is_complete
from webstudio.command_engine.help import command_help
from webstudio.command_engine.language import (
    SEPARATOR, CommandError, canonical_action_name, escape_piece,
    parse_command, split_arguments,
)
from webstudio.actions import registry as action_registry
from webstudio.variables.tree import VariablePathError, find_variable
from webstudio.ai.agent.tools.actions import _action_help
from webstudio.ai.agent.tools.common import (
    AGENT_COMMAND_IDS, _AGENT_COMMAND_SET, ToolError, _guard_writable,
    _json_result, _internal_command_id, _public_command_id,
    _public_command_line,
)

def _command_help(window, arguments):
    raw_id = str(arguments.get("id") or "").strip()
    command_id = _internal_command_id(raw_id)
    action_ref = str(arguments.get("action") or "").strip()
    if action_ref and not command_id:
        raise ToolError(
            "The action argument is used with actions\\add or actions\\edit. "
            "Also pass id=\"actions\\add\" or id=\"actions\\edit\".")
    if command_id:
        command = find_command(command_id)
        if command is None or command_id not in _AGENT_COMMAND_SET:
            raise ToolError(
                f"There is no agent command called \"{raw_id or command_id}\".")
        result = command_help(command)
        result["id"] = _public_command_id(command_id)
        if command_id == "actions/add":
            result["argument_rule"] = (
                "Write the command as a command-palette line, for example "
                "actions\\add\\Open_URL\\url=https://example.com. The part "
                "after actions\\add is the action name by itself; settings "
                "follow as key=value. Do not write action=Open_URL.")
        elif command_id == "actions/edit":
            result["argument_rule"] = (
                "Write the command as a command-palette line, for example "
                "actions\\edit\\<id>\\setting=value. The part after "
                "actions\\edit is the action id by itself; settings follow "
                "as key=value. Do not write action=<id>.")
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
            # Keep the bulky catalog detail after the small, actionable
            # fields so a truncated result still contains the exact call.
            result["action_help"] = action_help
        if command_id in ("actions/add", "actions/edit") and not action_ref:
            result["action_help_hint"] = (
                "Pass action=<action name> for actions\\add, or "
                "action=<action id> for actions\\edit, to get that action's "
                "exact required, defaulted, and optional settings from the "
                "action catalog, plus a ready-to-use command line.")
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
                "actions/add", "actions/edit"),
        })
    return {
        "commands": result,
        "hint": ("For actions\\add and actions\\edit, call get_command_help "
                 "with id and action=<action name or id> to get the exact "
                 "settings generated from the action action_registry."),
    }

def _build_command_line(command_id, arguments):
    return _public_command_line(command_id, arguments)

def _command_pieces(container, label="arguments"):
    raw_arguments = container.get("arguments", [])
    if raw_arguments is None:
        raw_arguments = []
    if not isinstance(raw_arguments, list):
        raise ToolError(f"{label} must be an array of strings.")
    pieces = []
    for item in raw_arguments:
        if item is None or isinstance(item, (dict, list)):
            raise ToolError("Each command argument must be a single string.")
        pieces.append(str(item))
    return pieces

_ACTION_REF_COMMANDS = frozenset({
    "actions/add",
    "actions/edit",
    "actions/delete",
    "actions/parent",
    "actions/unparent",
    "actions/move_above",
    "actions/move_under",
})


def _normalize_command_pieces(command_id, pieces):
    """Accept the obvious ways a model repeats the command in its arguments."""
    normalized = [str(item) for item in pieces]
    if not normalized:
        return normalized

    # Arguments start *after* the command id.  Repeating the id is never a
    # meaningful action name or action id.
    repeated = {command_id, command_id.replace("/", SEPARATOR)}
    while normalized and normalized[0].strip() in repeated:
        normalized.pop(0)
    if not normalized:
        return normalized

    if command_id not in _ACTION_REF_COMMANDS:
        return normalized

    first = normalized[0].strip()
    key, separator, value = first.partition("=")
    if not separator or key.strip().lower() != "action":
        return normalized

    # ``action=Open_URL`` is the step label written as a setting.  Only
    # rewrite it when the value is a real action name, so a typo still gets
    # the catalog's normal error.
    candidate = canonical_action_name(value.strip())
    if command_id == "actions/add" and action_registry.get_spec(candidate) is None:
        return normalized
    if candidate:
        normalized[0] = candidate
    return normalized

def _pieces_from_command_line(text):
    """Read a command-palette line into its command id and arguments."""
    line = str(text or "").strip()
    if not line:
        raise ToolError("The command line is empty.")

    # Accept the internal ``actions/add`` spelling too, but turn it into the
    # public form before parsing so the model and the user see one syntax.
    if SEPARATOR not in line and line in _AGENT_COMMAND_SET:
        line = _public_command_id(line)
    for command_id in sorted(_AGENT_COMMAND_SET, key=len, reverse=True):
        prefix = command_id + SEPARATOR
        if line.startswith(prefix):
            line = _public_command_id(command_id) + line[len(command_id):]
            break

    try:
        command, tail = parse_command(line)
    except CommandError as exc:
        raise ToolError(str(exc)) from exc
    command_id = str(command.get("id") or "")
    if command_id not in _AGENT_COMMAND_SET:
        raise ToolError(
            f"\"{_public_command_id(command_id)}\" is not a command the "
            "agent may run.")
    pieces = []
    for item in split_arguments(tail):
        if isinstance(item, tuple):
            pieces.append(f"{item[0]}={item[1]}")
        else:
            pieces.append(str(item))
    return command_id, _normalize_command_pieces(command_id, pieces)

def _looks_like_full_command_line(text):
    """Whether text already contains the arguments after the command id."""
    text = str(text or "").strip()
    if not text:
        return False
    if SEPARATOR in text:
        if text.count(SEPARATOR) >= 2:
            return True
        # ``actions/add\Open_URL`` mixes the internal id with the public
        # separator; it is still a full line, not a bare command id.
        for command_id in _AGENT_COMMAND_SET:
            if text.startswith(command_id + SEPARATOR):
                return True
        return False
    return "/" in text and text not in _AGENT_COMMAND_SET

def _read_command_requests(arguments):
    """Read full command-palette lines, or the older command/arguments form."""
    raw_commands = arguments.get("commands")
    if raw_commands is None and isinstance(arguments.get("command"), list):
        # Be forgiving when a model names the array "command" by mistake.
        raw_commands = arguments.get("command")
    if isinstance(raw_commands, str):
        # One command line is a common shorthand for a one-item batch.
        raw_commands = [raw_commands]
    if raw_commands is not None:
        if not isinstance(raw_commands, list):
            raise ToolError(
                "commands must be an array of command lines or objects.")
        if not raw_commands:
            raise ToolError("commands must contain at least one command.")
        requests = []
        for index, item in enumerate(raw_commands):
            if isinstance(item, str):
                command_id, pieces = _pieces_from_command_line(item)
                requests.append((command_id, pieces))
                continue
            if isinstance(item, dict):
                command_text = str(item.get("command") or "").strip()
                if not command_text:
                    raise ToolError(f"commands[{index}] has no command id.")
                raw_arguments = item.get("arguments")
                has_arguments = raw_arguments not in (None, [])
                if _looks_like_full_command_line(command_text):
                    if has_arguments:
                        raise ToolError(
                            f"commands[{index}] mixes a full command line "
                            "with an arguments array; use one or the other.")
                    command_id, pieces = _pieces_from_command_line(
                        command_text)
                else:
                    command_id = _internal_command_id(command_text)
                    pieces = _normalize_command_pieces(
                        command_id,
                        _command_pieces(
                            item, f"commands[{index}].arguments"))
                requests.append((command_id, pieces))
                continue
            if isinstance(item, (list, tuple)):
                # A compact [command_id, argument, ...] form is also accepted.
                if not item:
                    raise ToolError(f"commands[{index}] has no command id.")
                command_id = _internal_command_id(
                    str(item[0] or "").strip())
                pieces = []
                for value in item[1:]:
                    if value is None or isinstance(value, (dict, list)):
                        raise ToolError(
                            "Each command argument must be a single string.")
                    pieces.append(str(value))
                requests.append((
                    command_id,
                    _normalize_command_pieces(command_id, pieces)))
                continue
            raise ToolError(
                f"commands[{index}] must be a command line, an object with "
                "command and arguments, or [command_id, argument, ...].")
        return requests, True

    command_text = str(arguments.get("command") or "").strip()
    if not command_text:
        raise ToolError(
            "The command line is required. Pass commands=[...] to run "
            "one or more commands.")
    raw_arguments = arguments.get("arguments")
    has_arguments = raw_arguments not in (None, [])
    if _looks_like_full_command_line(command_text):
        if has_arguments:
            raise ToolError(
                "Do not mix a full command line with an arguments array; "
                "use one or the other.")
        command_id, pieces = _pieces_from_command_line(command_text)
        return [(command_id, pieces)], False
    command_id = _internal_command_id(command_text)
    pieces = _normalize_command_pieces(
        command_id, _command_pieces(arguments, "arguments"))
    return [(command_id, pieces)], False

def _parse_command_request(command_id, pieces):
    if command_id not in _AGENT_COMMAND_SET:
        raise ToolError(
            f"\"{_public_command_id(command_id)}\" is not a command the "
            "agent may run.")
    command = find_command(command_id)
    if command is None:
        raise ToolError(
            f"There is no command called \"{_public_command_id(command_id)}\".")
    line = _build_command_line(command_id, pieces)
    try:
        parsed, tail = parse_command(line)
    except CommandError as exc:
        raise ToolError(str(exc)) from exc
    if parsed["id"] != command_id:
        raise ToolError("The command line did not match the command id.")
    return command, line, parsed, tail

def _written_action_settings(pieces):
    """The key=value settings in a command's raw argument list."""
    settings = {}
    for piece in pieces or ():
        key, separator, value = str(piece).partition("=")
        key = key.strip()
        if separator and key:
            settings[key] = value.strip()
    return settings

def _action_validation_problems(window, command_id, pieces):
    """The catalog's explanation for an incomplete add/edit, if any."""
    if window is None or not pieces:
        return []
    name = ""
    if command_id == "actions/add":
        name = canonical_action_name(str(pieces[0]))
        if action_registry.get_spec(name) is None:
            return [f'There is no action called "{pieces[0]}".']
        settings, placement = split_action_placement(
            _written_action_settings(pieces[1:]))
        try:
            check_action_settings(name, settings)
        except CommandError as exc:
            return [str(exc)]
        if placement:
            try:
                action_placement_target(
                    getattr(window, "actions", []) or [], placement)
            except ActionTreeError as exc:
                return [str(exc)]
        action = action_with_settings(
            window, {"name": name}, settings)
        return action_registry.validate_action(
            action, variables=getattr(window, "variables", None))
    if command_id == "actions/edit":
        try:
            _path, action = action_path(
                getattr(window, "actions", []) or [], pieces[0])
        except ActionTreeError as exc:
            return [str(exc)]
        name = str(action.get("name") or "")
        settings = _written_action_settings(pieces[1:])
        if not settings:
            spec = action_registry.get_spec(name)
            if spec is not None and not spec.params:
                return ["This action has no editable settings."]
            return ["Pass at least one setting to change."]
        try:
            check_action_settings(name, settings)
        except CommandError as exc:
            return [str(exc)]
        merged = action_with_settings(window, action, settings)
        keys = setting_keys(name, settings)
        return action_registry.validate_action(
            merged, only=keys,
            variables=getattr(window, "variables", None))
    return []

def _check_command_ready(window, command_id, pieces, parsed, tail):
    _guard_writable(window, command_id, pieces)
    try:
        complete = is_complete(parsed, tail, window)
    except CommandError as exc:
        raise ToolError(str(exc)) from exc
    # ``is_complete`` only counts the arguments a command needs.  It cannot
    # know whether an actions/add name exists or whether a setting belongs to
    # that action, so check the catalog before the user is asked to approve a
    # command that is guaranteed to fail.
    try:
        problems = _action_validation_problems(window, command_id, pieces)
    except CommandError as exc:
        problems = [str(exc)]
    if not complete or problems:
        public_id = _public_command_id(command_id)
        hint = f'Call get_command_help with id="{public_id}"'
        if command_id in ("actions/add", "actions/edit"):
            hint += (f" and action=<action name for {public_id}, or action "
                     "ID for actions\\edit>")
        detail = ""
        if problems:
            detail = " The catalog says: " + " ".join(problems)
        raise ToolError(
            "The command is incomplete or cannot be used on this project."
            f"{detail} {hint} for the exact required and optional settings, "
            "then try again.")

def _command_warning(window, command_id, pieces):
    warning = ""
    if command_id == "edit/undo":
        warning = (
            "Undo may also revert the most recent change you made yourself, "
            "not only the agent's change."
        )
    elif command_id == "settings/set":
        for item in pieces:
            key, _equals, value = item.partition("=")
            if key.strip().lower() == "lock" and value.strip().lower() in (
                    "true", "1", "yes", "on"):
                warning = (
                    "This will lock the project, so no further changes can "
                    "be made until it is unlocked."
                )
                break
    elif command_id == "actions/delete" and pieces:
        try:
            _path, target = action_path(window.actions, pieces[0])
        except ActionTreeError:
            target = None
        children = target.get("children") if isinstance(target, dict) else None
        if isinstance(children, list) and children:
            warning = "This deletes the action and everything inside it."
    elif command_id == "variables/delete" and pieces:
        try:
            _parent, _key, target = find_variable(
                window.variables, pieces[0])
        except VariablePathError:
            target = None
        if isinstance(target, (dict, list)) and target:
            warning = "This deletes the variable and everything inside it."
    return warning

def _prepare_run_command(window, arguments):
    requests, is_batch = _read_command_requests(arguments)
    items = []
    for index, (command_id, pieces) in enumerate(requests):
        command, line, parsed, tail = _parse_command_request(
            command_id, pieces)
        # A later command may depend on one before it, so only the first is
        # checked against the project before approval.  Execution checks each
        # command in order again, after the earlier ones have run.
        if not is_batch or index == 0:
            _check_command_ready(window, command_id, pieces, parsed, tail)
        items.append({
            "command_id": _public_command_id(command_id),
            "pieces": pieces,
            "line": line,
            "summary": str(command.get("name") or _public_command_id(command_id)),
            "warning": _command_warning(window, command_id, pieces),
        })

    if len(items) == 1:
        item = items[0]
        return {
            "tool": "run_command",
            "kind": "write",
            "command_id": item["command_id"],
            "line": item["line"],
            "summary": item["summary"],
            "detail": item["line"],
            "warning": item["warning"],
            "arguments": arguments,
        }

    warnings = []
    for index, item in enumerate(items, 1):
        if item["warning"]:
            warnings.append(f"{index}. {item['warning']}")
    return {
        "tool": "run_command",
        "kind": "write",
        "commands": items,
        "summary": f"Run {len(items)} commands",
        "detail": "\n".join(item["line"] for item in items),
        "warning": "\n".join(warnings),
        "arguments": arguments,
    }

def _execute_command_batch(window, items):
    """Run a batch in order, checking each command against the current state."""
    target = command_target(window)
    with command_batch(target):
        return _run_command_batch(window, target, items)


def _run_command_batch(window, target, items):
    results = []
    total = len(items)
    for index, item in enumerate(items, 1):
        line = str(item.get("line") or "")
        command_id = str(item.get("command_id") or "")
        pieces = item.get("pieces")
        if not isinstance(pieces, list):
            pieces = []
        try:
            parsed, tail = parse_command(line)
            _check_command_ready(window, command_id, pieces, parsed, tail)
            message = carry_out(target, line)
        except Exception as exc:
            failure = str(exc).strip() or exc.__class__.__name__
            results.append(f"{index}. {line}\nFailed: {failure}")
            if index > 1:
                count = index - 1
                results.append(
                    f"{count} earlier command{'s' if count != 1 else ''} "
                    f"succeeded and {'remain' if count != 1 else 'remains'} "
                    "applied. This batch is not rolled back.")
            else:
                results.append("No command was applied.")
            if total > 1:
                results.append(
                    f"Stopped after {index} of {total} commands; later "
                    "commands were not attempted.")
            return {
                "ok": False,
                "applied": index - 1,
                "failed_index": index,
                "total": total,
                "content": "\n\n".join(results),
            }
        results.append(f"{index}. {line}\n{message or 'Done.'}")
    return {"ok": True, "content": "\n\n".join(results)}
