# -*- coding: utf-8 -*-
"""The Fullscreen_Window action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Fullscreen_Window", "Browser - Navigation & Sessions",
               "Put browser window into full screen mode", ())

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    require_driver(ctx.driver, ctx.name).fullscreen_window()

ACTION = action(SPEC, run=run)
