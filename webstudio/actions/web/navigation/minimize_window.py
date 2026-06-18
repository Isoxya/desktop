# -*- coding: utf-8 -*-
"""The Minimize_Window action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Minimize_Window", "Browser - Navigation & Sessions",
               "Minimize browser window", ())

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    require_driver(ctx.driver, ctx.name).minimize_window()

ACTION = action(SPEC, run=run)
