# -*- coding: utf-8 -*-
"""The User_Prompt_Ask_for_User_Input action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.actions.registry import action
from webstudio.app.events import UserPrompt

SPEC = ActionSpec(
        "User_Prompt_Ask_for_User_Input", "Scripting & Automation",
        "Pause execution and prompt user for input value",
        (
            Param("question", "Prompt Title / Question", ParamType.TEXT,
                  default="Input Required", required=False),
            save_to("Save answer into variable name", accepts=(str,),
                     default="user_input"),
        ),
    )

import queue

from webstudio.actions.runtime.errors import ControlFlow

def run(ctx):
    action = ctx.action
    title = action.get("question", "Input Required")
    destination = ctx.dest("save_to", "user_input")
    answers = queue.Queue()
    ctx.pw.ui_queue.put(UserPrompt(title, title, answers.put))
    while True:
        try:
            user_value = answers.get(timeout=0.25)
            break
        except queue.Empty:
            if ctx.check_stop():
                return ControlFlow.STOP
    ctx.runtime_vars[destination] = user_value
    ctx.notify()

ACTION = action(SPEC, run=run)
