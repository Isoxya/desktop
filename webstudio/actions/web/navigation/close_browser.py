# -*- coding: utf-8 -*-
"""The Close_Browser action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Close_Browser", "Browser - Navigation & Sessions",
               "Close entire browser session and quit", ())



def run(ctx):
    if ctx.driver:
        ctx.driver.quit()
    ctx.driver = None
    ctx.pw.active_driver = None

ACTION = action(SPEC, run=run)
