# -*- coding: utf-8 -*-
"""The Open_New_Window action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Open_New_Window", "Browser - Navigation & Tabs",
    "Open a new browser tab and make it the active window. The built-in "
    "browser uses its panel's single tab strip; separate OS-level windows "
    "are not available.",
    (),
    catalog_summary="Open a new browser window",
    notes="The new tab starts at about:blank, so call Open_URL next to load a "
          "page. Because the built-in browser uses one tab strip, this "
          "behaves like Open_New_Tab and does not create a separate OS "
          "window. Focus moves to the new tab; use Switch_Tab to move between "
          "tabs. No result is stored.",
)

from webstudio.actions.runtime.browser import start_driver

def run(ctx):
    ctx.driver = start_driver(ctx.pw, ctx.driver)
    ctx.driver.switch_to.new_window("window")

ACTION = action(SPEC, run=run)
