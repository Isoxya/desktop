# -*- coding: utf-8 -*-
"""The Run_Shell_Command_Script action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Run_Shell_Command_Script", "Scripting & Automation",
        "Execute local shell command or script and capture output",
        (
            Param("command", "Shell Command / Script", ParamType.CODE,
                  placeholder="python3 script.py", danger=True),
            save_to("Save output into variable name", accepts=(str,),
                     default="shell_output"),
        ),
        danger=True,
        notes="Goes through the user's shell; there is no timeout today.",
    )

import subprocess

from webstudio.actions.runtime.errors import ControlFlow
from webstudio.actions.runtime.process import stop_process

def run(ctx):
    action = ctx.action
    command = str(ctx.res(action.get("command", "")))
    destination = ctx.dest("save_to", "shell_output")
    ctx.log(f"[VERBOSE] Running shell command: {command}")
    proc = subprocess.Popen(
        command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, start_new_session=True)
    ctx.pw.active_process = proc
    try:
        while True:
            try:
                stdout, stderr = proc.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if getattr(ctx.pw, "stop_requested", False):
                    stop_process(proc)
                    try:
                        stdout, stderr = proc.communicate(timeout=2)
                    except subprocess.TimeoutExpired:
                        stop_process(proc, force=True)
                        stdout, stderr = proc.communicate()
                    return ControlFlow.STOP
    finally:
        if getattr(ctx.pw, "active_process", None) is proc:
            ctx.pw.active_process = None
    if getattr(ctx.pw, "stop_requested", False):
        return ControlFlow.STOP
    ctx.runtime_vars[destination] = (stdout or "").strip()
    ctx.notify()
    if proc.returncode != 0:
        ctx.warn(
            f"WARNING: shell command exited with code "
            f"{proc.returncode}: {(stderr or '').strip()}")

ACTION = action(SPEC, run=run)
