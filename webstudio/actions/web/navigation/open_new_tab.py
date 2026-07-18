# -*- coding: utf-8 -*-
"""The Open_New_Tab action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Open_New_Tab", "Browser - Navigation & Tabs",
    "Open a new blank browser tab and make it the active tab, starting the "
    "browser if needed. The previous tab stays open.",
    (),
    catalog_summary="Open a new blank tab",
    notes="The new tab starts at about:blank, so call Open_URL next to load a "
          "page. Focus moves to the new tab; use Switch_Tab with index -1 or "
          "another index to return to a previous tab. Opening a tab resets the "
          "frame context. No result is stored.",
)

from webstudio.actions.runtime.browser import start_driver

def run(ctx):
    ctx.driver = start_driver(ctx.pw, ctx.driver)
    ctx.driver.switch_to.new_window("tab")

ACTION = action(SPEC, run=run)
