# -*- coding: utf-8 -*-
"""The Close_Browser action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Close_Browser", "Browser - Navigation & Tabs",
    "Quit the automation browser session and clear the active driver. Later "
    "browser actions fail until a navigation action such as Open_URL or "
    "Open_New_Tab starts a new session.",
    (),
    catalog_summary="Quit the browser session",
    notes="Closes the tabs and windows controlled by the run; with the "
          "built-in browser only tabs opened by the automation are closed, so "
          "manual tabs can stay open. Files already downloaded into the run "
          "are kept. Put this in a Finally block when the browser should not "
          "stay open after a failure. No result is stored.",
)



def run(ctx):
    if ctx.driver:
        ctx.driver.quit()
    ctx.driver = None
    ctx.pw.active_driver = None

ACTION = action(SPEC, run=run)
