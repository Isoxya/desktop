# -*- coding: utf-8 -*-
"""The Maximize_Window action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Maximize_Window", "Browser - Navigation & Sessions",
               "Expand browser window to maximum screen size", ())

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    require_driver(ctx.driver, ctx.name).maximize_window()

ACTION = action(SPEC, run=run)
