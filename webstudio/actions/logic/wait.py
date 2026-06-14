# -*- coding: utf-8 -*-
"""The Wait action: its catalog entry and settings."""

from webstudio.actions.registry import action
from webstudio.actions.runtime.support import interruptible_sleep
from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)

SPEC = ActionSpec(
    "Wait", "Logic & Control Flow",
    "Pause workflow execution for a fixed duration.",
    (
        Param(
            "seconds", "Duration (seconds)", ParamType.NUMBER,
            default="1", placeholder="1.5",
            help="Seconds to pause, as a number or an @variable that holds "
                 "one. Decimal values are allowed; zero or a negative value "
                 "returns immediately.",
        ),
    ),
    catalog_summary="Pause the workflow for a fixed number of seconds",
    notes="Blocks the current workflow for the requested time. The wait is "
          "checked roughly every 100 ms, so Stop ends it early. No result is "
          "stored. Use Wait_for_Element_Visible, Wait_for_Page_to_Load, or another "
          "Wait_for_* action when the workflow must wait for a condition "
          "instead of a fixed duration.",
)


def run(ctx):
    duration = float(ctx.res(ctx.action.get("seconds", "1")))
    interruptible_sleep(ctx.pw, duration)


ACTION = action(SPEC, run=run)
