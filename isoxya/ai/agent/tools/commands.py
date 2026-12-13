# -*- coding: utf-8 -*-
"""Parsing, validating and running project commands for the agent."""

from isoxya.app.session import command_target
from isoxya.actions.tree import (
    ActionTreeError, action_path, action_placement_target, split_action_placement,
)
from isoxya.command_engine.batch import command_batch
from isoxya.command_engine.builders import (
    action_with_settings, setting_keys,
)
from isoxya.command_engine.checks.actions import check_action_settings
from isoxya.command_engine.definitions import (
    find_command,
)
from isoxya.command_engine.engine import carry_out, is_complete
from isoxya.command_engine.help import ordered_step_lines
from isoxya.command_engine.outcomes import CommandOutcome
from isoxya.command_engine.language import (
    SEPARATOR, CommandError, canonical_action_name, parse_command, split_arguments,
)
from isoxya.actions import registry as action_registry
from isoxya.variables.tree import VariablePathError, find_variable
from isoxya.ai.agent.tools.actions import _missing_required_note
from isoxya.ai.agent.tools.run import _run_request_preview
from isoxya.ai.agent.tools.common import (
    AGENT_COMMAND_IDS, _AGENT_COMMAND_SET, ToolError, _guard_writable,
    _internal_command_id, _public_command_id,
    _public_command_line, _written_action_settings,
)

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
    "actions/execute",
    "actions/edit",
    "actions/delete",
    "actions/parent",
    "actions/unparent",
    "actions/move_above",
    "actions/move_under",
})


RUN_COMMAND_IDS = frozenset({
    "actions/execute",
    "run/action",
    "run/document",
    "run/stop",
})
_WRITE_COMMAND_IDS = frozenset(AGENT_COMMAND_IDS) - RUN_COMMAND_IDS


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
        message = str(exc)
        if ("There is no command called" in message
                or "not something the palette can work on" in message):
            message += (
                " Call help to list the commands the agent may run, or pass "
                "id=<command> for its ordered steps.")
        raise ToolError(message) from exc
    command_id = str(command.get("id") or "")
    if command_id not in _AGENT_COMMAND_SET:
        raise ToolError(
            f"\"{_public_command_id(command_id)}\" is not a command the "
            "agent may run. Call help to list the commands the agent may "
            "run.")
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
            "agent may run. Call help to list the commands the agent may "
            "run.")
    command = find_command(command_id)
    if command is None:
        raise ToolError(
            f"There is no command called "
            f"\"{_public_command_id(command_id)}\". Call help to list the "
            "commands the agent may run.")
    line = _public_command_line(command_id, pieces)
    try:
        parsed, tail = parse_command(line)
    except CommandError as exc:
        raise ToolError(str(exc)) from exc
    if parsed["id"] != command_id:
        raise ToolError("The command line did not match the command id.")
    return command, line, parsed, tail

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
        # An unfinished card is allowed.  Validate the settings that were
        # actually written, but do not reject the add because a required
        # setting is still blank; the warning after the add says what is
        # missing and how to finish it.
        keys = setting_keys(name, settings)
        return action_registry.validate_action(
            action, only=keys,
            variables=getattr(window, "variables", None))
    if command_id == "actions/execute":
        name = canonical_action_name(str(pieces[0]))
        spec = action_registry.get_spec(name)
        if spec is None:
            return [f'There is no action called "{pieces[0]}".']
        if spec.is_block:
            return [
                "actions\\execute runs one ordinary action. Use run\\action "
                "for a block or a saved scope."]
        settings, placement = split_action_placement(
            _written_action_settings(pieces[1:]))
        if placement:
            return [
                "actions\\execute cannot place an action. It is not saved "
                "in the project."]
        try:
            check_action_settings(name, settings)
        except CommandError as exc:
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
    if command_id == "run/stop":
        # Stopping is meaningful exactly while a run is active, so the normal
        # idle-project check must not reject it.
        return
    if command_id in RUN_COMMAND_IDS:
        if getattr(window, "is_running", False):
            raise ToolError(
                "The automation is already running. Stop it before "
                "starting another run.")
        try:
            _run_request_preview(window, command_id, pieces)
        except CommandError as exc:
            raise ToolError(str(exc)) from exc
        return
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
        if command_id in ("actions/add", "actions/execute"):
            hint = (
                f'Call help with id="{public_id}" and action=<action>. It '
                "returns the required, defaulted, and optional settings plus "
                "a ready-to-run run_command call.")
        elif command_id == "actions/edit":
            hint = (
                'Call help with id="actions\\edit" and action=<action id>. It '
                "returns the current settings and a ready-to-run run_command "
                "call.")
        else:
            hint = (
                f'Call help with id="{public_id}" for the ordered arguments '
                "and an example command.")
        detail = (
            " ".join(problems)
            if problems else "required arguments are missing or invalid")
        message = (
            "The command could not be prepared.\n"
            f"Command: {public_id}\n"
            f"Why: {detail}")
        if not complete:
            command = find_command(command_id)
            steps = ordered_step_lines(command) if command is not None else []
            if steps:
                message += "\nSteps:\n" + "\n".join(steps)
        raise ToolError(f"{message}\nNext: {hint}")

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

def _batch_summary(items):
    writes = sum(1 for item in items if item["risk"] == "write")
    runs = len(items) - writes
    parts = []
    if writes:
        parts.append(f"{writes} write{'s' if writes != 1 else ''}")
    if runs:
        parts.append(f"{runs} run{'s' if runs != 1 else ''}")
    return ", ".join(parts) or f"{len(items)} commands"


def _prepare_run_command(window, arguments):
    requests, is_batch = _read_command_requests(arguments)
    run_positions = [
        index for index, (command_id, _pieces) in enumerate(requests)
        if command_id in RUN_COMMAND_IDS
    ]
    if any(index != len(requests) - 1 for index in run_positions):
        raise ToolError(
            "A run request must be the last command in a batch. A batch "
            "cannot run an action it just added, because its id is only known "
            "after the write.")
    if len(run_positions) > 1:
        raise ToolError("A batch can contain at most one run request.")
    items = []
    for index, (command_id, pieces) in enumerate(requests):
        command, line, parsed, tail = _parse_command_request(
            command_id, pieces)
        # A later write may depend on one before it, so only the first write
        # is checked against the project before approval. Execution checks
        # each command in order again, after the earlier ones have run. A run
        # is always checked now because its capability verdict must be known
        # before the approval card is shown.
        if not is_batch or index == 0 or command_id in RUN_COMMAND_IDS:
            _check_command_ready(window, command_id, pieces, parsed, tail)
        request = None
        risk = "write"
        capabilities = []
        if command_id in RUN_COMMAND_IDS:
            request = _run_request_preview(window, command_id, pieces)
            if request:
                risk = str(request.get("risk") or "execute")
                capabilities = list(request.get("capabilities") or ())
            else:
                risk = "execute"
        settings = _written_action_settings(pieces[1:])
        selector = str(settings.get("selector") or settings.get("locator_value")
                       or settings.get("target") or "")
        items.append({
            "command_id": _public_command_id(command_id), "pieces": pieces,
            "line": line, "selector": selector,
            "summary": str(command.get("name") or _public_command_id(command_id)),
            "warning": _command_warning(window, command_id, pieces),
            "risk": risk, "capabilities": capabilities,
            "run_request": request,
        })
    is_run = bool(run_positions)
    if len(items) == 1 and not is_run:
        item = items[0]
        return {
            "tool": "run_command", "kind": "write",
            "command_id": item["command_id"], "line": item["line"],
            "summary": item["summary"], "detail": item["line"],
            "warning": item["warning"], "risk": "write",
            "arguments": arguments,
        }
    warnings = [f"{index}. {item['warning']}" for index, item in
                enumerate(items, 1) if item["warning"]]
    capabilities = sorted({
        capability for item in items for capability in item["capabilities"]
    })
    risk = "write"
    if is_run:
        risk = "destructive" if "destructive" in capabilities else "execute"
    return {
        "tool": "run_command", "kind": "do" if is_run else "write",
        "commands": items,
        "command_id": (
            items[0]["command_id"] if len(items) == 1 else "batch"),
        "selector": next(
            (item["selector"] for item in items if item["selector"]), ""),
        "summary": _batch_summary(items),
        "detail": "\n".join(item["line"] for item in items),
        "warning": "\n".join(warnings), "risk": risk,
        "capabilities": capabilities,
        "destructive": "destructive" in capabilities,
        "agent_allowed": all(item["risk"] != "write" for item in items),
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
        command_id = _internal_command_id(
            str(item.get("command_id") or ""))
        pieces = item.get("pieces")
        if not isinstance(pieces, list):
            pieces = []
        try:
            parsed, tail = parse_command(line)
            _check_command_ready(window, command_id, pieces, parsed, tail)
            outcome = carry_out(target, line)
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
        run_request = (
            outcome.run_request if isinstance(outcome, CommandOutcome) else None)
        message = (
            outcome.message if isinstance(outcome, CommandOutcome) else outcome)
        if run_request is not None:
            if index != total:
                return {
                    "ok": False,
                    "applied": index - 1,
                    "failed_index": index,
                    "total": total,
                    "content": (
                        "A run request must be the last command and was not "
                        "started."),
                }
            from isoxya.ai.agent.tools.run import _start_run_request
            started = _start_run_request(window, run_request)
            if not started.get("ok"):
                results.append(
                    f"{index}. {line}\n"
                    f"{started.get('content') or 'The run could not start.'}")
                return {
                    "ok": False,
                    "applied": index - 1,
                    "failed_index": index,
                    "total": total,
                    "content": "\n\n".join(results),
                }
            return {
                "ok": True,
                "applied": index - 1,
                "await_run": started.get("await_run"),
            }
        note = _missing_required_note(window, command_id, pieces)
        if note:
            message = f"{message or 'Done.'}\n{note}"
        results.append(f"{index}. {line}\n{message or 'Done.'}")
    return {"ok": True, "content": "\n\n".join(results)}
