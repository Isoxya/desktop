# -*- coding: utf-8 -*-
"""The Open_New_Window action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Open_New_Window", "Browser - Navigation & Sessions",
               "Open and switch focus to a new browser window", (),
               notes="The built-in browser opens a tab for this today.")

from webstudio.actions.runtime.browser import start_driver

def run(ctx):
    ctx.driver = start_driver(ctx.pw, ctx.driver)
    ctx.driver.switch_to.new_window("window")

ACTION = action(SPEC, run=run)
