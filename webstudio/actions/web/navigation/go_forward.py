# -*- coding: utf-8 -*-
"""The Go_Forward action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Go_Forward", "Browser - Navigation & Sessions",
               "Navigate forward in browser history", ())

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    require_driver(ctx.driver, ctx.name).forward()

ACTION = action(SPEC, run=run)
