# -*- coding: utf-8 -*-
"""The Open_New_Window action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Open_New_Window", "Browser - Navigation & Tabs",
    "Open a new browser window and make it the active window. The built-in "
    "browser opens a new tab in its panel instead.",
    (),
    catalog_summary="Open a new browser window",
    notes="The new window starts at about:blank, so call Open_URL next to load "
          "a page. With the built-in browser this behaves like Open_New_Tab "
          "because the panel uses one tab strip, while an external browser "
          "gets a separate OS window. Focus moves to the new window; use "
          "Switch_Tab to move between its tabs. No result is stored.",
)

from webstudio.actions.runtime.browser import start_driver

def run(ctx):
    ctx.driver = start_driver(ctx.pw, ctx.driver)
    ctx.driver.switch_to.new_window("window")

ACTION = action(SPEC, run=run)
