# -*- coding: utf-8 -*-
"""The Get_Current_URL action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, save_to,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Get_Current_URL", "Browser - Data Extraction & Waits",
        "Capture active browser URL address",
        (save_to("Save into variable name", accepts=(str,),
                  default="current_url"),),
    )

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    destination = ctx.dest("save_to", "current_url")
    ctx.runtime_vars[destination] = driver.current_url
    ctx.notify()

ACTION = action(SPEC, run=run)
