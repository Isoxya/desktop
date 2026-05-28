# -*- coding: utf-8 -*-
"""The Close_Tab action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Close_Tab", "Browser - Navigation & Sessions",
               "Close current active browser tab", (),
               notes="Closing the last tab currently opens DuckDuckGo.")

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    if not ctx.driver:
        return
    driver = require_driver(ctx.driver, ctx.name)
    driver.close()
    handles = driver.window_handles
    if handles:
        driver.switch_to.window(handles[-1])

ACTION = action(SPEC, run=run)
