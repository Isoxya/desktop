# -*- coding: utf-8 -*-
"""The Wait action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Wait", "Logic & Control Flow",
        "Pause workflow execution for a duration",
        (
            Param("seconds", "Duration (seconds)", ParamType.NUMBER,
                  default="1"),
        ),
    )

from webstudio.actions.runtime.logging import interruptible_sleep

def run(ctx):
    duration = float(ctx.res(ctx.action.get("seconds", "1")))
    ctx.log(f"[VERBOSE] Waiting for {duration} seconds...")
    interruptible_sleep(ctx.pw, duration)

ACTION = action(SPEC, run=run)
