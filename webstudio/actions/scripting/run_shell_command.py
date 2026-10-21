# -*- coding: utf-8 -*-
"""The Run_Shell_Command_Script action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Run_Shell_Command_Script", "Scripting",
        "Run a local command or script and save its standard output as text. "
        "Commands run as an argument list by default, or through the system "
        "shell when Use Shell is enabled; a timeout or Stop kills the whole "
        "process group.",
        (
            Param("command", "Shell Command / Script", ParamType.CODE,
                  placeholder="python3 script.py", danger=True,
                  help="With Use Shell off, the text is split into an "
                       "argument list with shell-style quoting, so pipes and "
                       "redirection are passed as literal arguments. With Use "
                       "Shell on, it goes to the system shell and gains "
                       "pipes, redirection, globbing, and expansion. The "
                       "whole setting may be an @variable holding the command "
                       "text."),
            Param("shell", "Use Shell", ParamType.BOOLEAN,
                  required=False, default=False, danger=True,
                  help="False splits the command into an argument list and "
                       "runs it directly, so shell metacharacters are "
                       "literal. True runs the command through the system "
                       "shell, enabling pipes, redirection, globbing, and "
                       "shell expansion. Enable only for commands that need "
                       "shell syntax."),
            Param("cwd", "Working Directory", ParamType.DISK_PATH,
                  required=False, default="", placeholder="~/projects/my-app",
                  help="Working directory for the process. Empty uses the "
                       "app's working directory; '~' is expanded and a "
                       "relative path resolves from the app's working "
                       "directory. A missing directory makes the command fail "
                       "to start."),
            Param("env", "Extra Environment (JSON)", ParamType.JSON,
                  required=False, default="",
                  placeholder='{"API_BASE": "https://example.test"}',
                  help="JSON object of variables merged into the inherited "
                       "environment; values are converted to strings and null "
                       "becomes an empty string. Use {} or leave empty to "
                       "inherit the environment unchanged."),
            Param("stdin", "Standard Input", ParamType.MULTILINE,
                  required=False, default="",
                  placeholder="Ada Lovelace\n42",
                  help="Text written to the command's standard input; leave "
                       "empty to give it an immediate end of input. The whole "
                       "setting may be an @variable that holds the text."),
            Param("timeout", "Timeout (seconds)", ParamType.NUMBER,
                  required=False, default=30.0, placeholder="30",
                  help="Seconds before the process group is stopped and the "
                       "action fails; 0 waits indefinitely and empty falls "
                       "back to 30. The timer starts after the command "
                       "starts. Default 30."),
            save_to("Save output into variable name", accepts=(str,),
                     default="shell_output"),
            Param("save_stderr", "Save stderr into variable name",
                  ParamType.VARIABLE, required=False, default="",
                  accepts=(str,),
                  help="Variable name, without @, that receives stderr as "
                       "text. Leave empty to discard stderr unless the "
                       "command exits non-zero, when it is included in the "
                       "warning."),
            Param("save_exit_code", "Save exit code into variable name",
                  ParamType.VARIABLE, required=False, default="",
                  accepts=(int,),
                  help="Variable name, without @, that receives the integer "
                       "exit code. Leave empty to discard the code; a "
                       "non-zero exit still logs a warning."),
        ),
        catalog_summary="Run a local shell command and capture stdout",
        danger=True,
        notes="Writes trimmed stdout to 'shell_output' by default; stderr and "
              "the integer exit code are saved only when their variable names "
              "are set. A non-zero exit code only logs a warning and does not "
              "fail the action, while a timeout raises an error and Stop "
              "cancels the run; both kill the process group. The command runs "
              "with the app user's permissions and environment plus any extra "
              "variables, so treat it as arbitrary code execution with no "
              "sandbox. Commands with side effects may be unsafe to repeat; "
              "check the exit code before retrying.",
    )

import json
import os
import subprocess

from webstudio.actions.runtime.errors import ControlFlow
from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.actions.runtime.process import communicate_interruptibly
from webstudio.platform.paths import normalize_user_path
from webstudio.platform.shell import split_command
from webstudio.secrets import redact_text


def _truthy(value):
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _timeout(ctx, raw):
    if raw in (None, ""):
        return 30.0
    value = ctx.res(raw)
    try:
        seconds = float(value)
    except (TypeError, ValueError) as exc:
        raise ActionError(
            f"The timeout must be a number, got {value!r}.",
            code="invalid_timeout") from exc
    if seconds < 0:
        raise ActionError(
            "The timeout cannot be negative.", code="invalid_timeout")
    return seconds or None


def _environment(ctx, raw):
    if raw in (None, ""):
        return None
    value = ctx.res(raw)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            value = json.loads(text)
        except ValueError as exc:
            raise ActionError(
                f"Extra Environment must be a JSON object: {exc}",
                code="invalid_environment") from exc
    if not isinstance(value, dict):
        raise ActionError(
            "Extra Environment must be a JSON object.",
            code="invalid_environment")
    environment = os.environ.copy()
    for key, item in value.items():
        if key in (None, ""):
            raise ActionError(
                "Extra Environment has an empty variable name.",
                code="invalid_environment")
        environment[str(key)] = "" if item is None else str(item)
    return environment


def _working_directory(ctx, raw):
    if raw in (None, ""):
        return None
    value = ctx.resolve_path(raw)
    text = normalize_user_path(str(value or "").strip())
    return os.path.abspath(os.path.expanduser(text)) if text else None


def _command_arguments(command, use_shell):
    if use_shell:
        if not str(command).strip():
            raise ActionError(
                "The shell command is empty.", code="invalid_arguments")
        return command
    try:
        arguments = split_command(command)
    except ValueError as exc:
        raise ActionError(
            f"The shell command could not be split into arguments: {exc}",
            code="invalid_arguments") from exc
    if not arguments:
        raise ActionError(
            "The shell command is empty.", code="invalid_arguments")
    return arguments


def run(ctx):
    action = ctx.action
    command = str(ctx.res(action.get("command", "")) or "")
    destination = ctx.dest("save_to", "shell_output")
    stderr_destination = ctx.dest("save_stderr", "")
    code_destination = ctx.dest("save_exit_code", "")
    use_shell = _truthy(ctx.res(action.get("shell", False)))
    timeout = _timeout(ctx, action.get("timeout", 30.0))
    environment = _environment(ctx, action.get("env", ""))
    cwd = _working_directory(ctx, action.get("cwd", ""))
    stdin_text = ctx.res(action.get("stdin", ""))
    if stdin_text is None:
        stdin_text = ""
    elif not isinstance(stdin_text, str):
        stdin_text = str(stdin_text)

    arguments = _command_arguments(command, use_shell)
    from webstudio.platform.process import popen_kwargs
    options = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
    }
    options.update(popen_kwargs(start_new_session=True))
    if stdin_text:
        options["stdin"] = subprocess.PIPE
    if cwd:
        options["cwd"] = cwd
    if environment is not None:
        options["env"] = environment

    try:
        proc = subprocess.Popen(
            arguments, shell=use_shell, **options)
    except OSError as exc:
        raise ActionError(
            f"The shell command could not start: {exc}",
            code="shell_start_failed") from exc

    ctx.pw.active_process = proc
    try:
        stdout, stderr, stopped, timed_out = communicate_interruptibly(
            proc,
            stop_check=lambda: getattr(ctx.pw, "stop_requested", False),
            timeout=timeout,
            stdin_text=stdin_text or None,
        )
    finally:
        if getattr(ctx.pw, "active_process", None) is proc:
            ctx.pw.active_process = None

    if stopped:
        return ControlFlow.STOP
    if timed_out:
        raise ActionError(
            f"The shell command exceeded its {timeout:g}-second timeout.",
            code="shell_timeout",
            details={
                "timeout": timeout,
                "stdout": redact_text((stdout or "").strip()),
                "stderr": redact_text((stderr or "").strip()),
            },
        )

    output = (stdout or "").strip()
    error_output = (stderr or "").strip()
    ctx.runtime_vars[destination] = output
    if stderr_destination:
        ctx.runtime_vars[stderr_destination] = error_output
    if code_destination:
        ctx.runtime_vars[code_destination] = int(proc.returncode)
    ctx.notify()

    if proc.returncode != 0:
        ctx.warn(
            f"WARNING: shell command exited with code "
            f"{proc.returncode}: {error_output}")

ACTION = action(SPEC, run=run)
