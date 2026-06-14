# -*- coding: utf-8 -*-
"""The Switch_Tab action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Switch_Tab", "Browser - Navigation & Tabs",
        "Switch the active tab to the tab at a zero-based index, or to a "
        "negative index counted from the end. All later browser actions use "
        "the newly selected tab.",
        (
            Param("index", "Tab Index", ParamType.INTEGER,
                  default="0", placeholder="0",
                  help="Zero-based index in the browser's tab list. 0 is the "
                       "first tab and -1 is the last tab. An @variable is "
                       "accepted. An index outside the open tabs raises an "
                       "error instead of being ignored."),
        ),
        catalog_summary="Switch to a tab by index",
        notes="Tab order follows the browser's current tab list, not the "
              "order in which the run opened them. Switching tabs clears any "
              "iframe context, so call Switch_to_Frame again if the target "
              "page has frames. An out-of-range index raises IndexError. Use "
              "Close_Tab to close a tab or Open_New_Tab to add one.",
    )

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    index = ctx.to_int(ctx.res(ctx.action.get("index", "0")))
    handles = driver.window_handles
    if not -len(handles) <= index < len(handles):
        raise IndexError(
            f"Tab index {index} out of range ({len(handles)} tabs open)")
    driver.switch_to.window(handles[index])

ACTION = action(SPEC, run=run)
