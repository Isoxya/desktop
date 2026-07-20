# -*- coding: utf-8 -*-
"""The User_Prompt_Ask_for_User_Input action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.actions.registry import action
from webstudio.app.events import UserPrompt

SPEC = ActionSpec(
        "User_Prompt_Ask_for_User_Input", "User Interaction",
        "Pause the workflow and show a modal dialog that asks the user to "
        "enter one line of text. The submitted text is saved to a variable; "
        "closing the dialog without submitting saves an empty string.",
        (
            Param("question", "Prompt Title / Question", ParamType.TEXT,
                  default="Input Required", required=False,
                  placeholder="Enter the order number",
                  help="Text shown as both the dialog title and the message. "
                       "Plain text only; @variables are not expanded. Leave "
                       "empty to show the default title and prompt. The "
                       "answer is a single line of text with no validation."),
            save_to("Save answer into variable name", accepts=(str,),
                     default="user_input"),
        ),
        catalog_summary="Pause and ask the user for one line of text",
        notes="Writes to 'user_input' by default. The dialog blocks the run "
              "until the user submits or closes it, and closing without "
              "submitting stores an empty string. The question text is used "
              "as both the dialog title and message and is literal text, so "
              "@variables are not expanded. A run stopped while the dialog is "
              "open ends without writing the variable, and an unattended run "
              "will wait indefinitely for a person.",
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
