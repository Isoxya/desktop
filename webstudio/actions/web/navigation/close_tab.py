# -*- coding: utf-8 -*-
"""The Close_Tab action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Close_Tab", "Browser - Navigation & Tabs",
    "Close the active browser tab and move focus to the last tab that remains. "
    "Does nothing when no browser is open.",
    (),
    catalog_summary="Close the active tab",
    notes="Focus moves to the last remaining tab after the close. Closing the "
          "last tab in the built-in browser opens a new DuckDuckGo tab; with "
          "an external browser it ends the session, so later browser actions "
          "need Open_URL or Open_New_Tab to start a new one. Use Close_Browser "
          "to end the whole automation session. No result is stored.",
)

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
