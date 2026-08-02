# -*- coding: utf-8 -*-
"""The Switch_to_Frame action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Switch_to_Frame", "Browser - Navigation & Tabs",
        "Switch the page context into an iframe by zero-based index, frame "
        "name, or element id. Later element actions search inside that frame.",
        (
            Param("frame", "Frame Name, ID, or Index", ParamType.TEXT,
                  placeholder="0, checkout-frame, or @variable",
                  help="A zero-based frame index such as 0, a frame name or "
                       "HTML id such as checkout-frame, or an @variable "
                       "holding either. Negative indexes are not supported."),
        ),
        catalog_summary="Enter an iframe context",
        notes="The target is looked up in the current page or current frame; "
              "calling this again enters a nested frame. Numeric text is sent "
              "as an index, and other text is matched as a frame name or id. "
              "Same-origin frames are fully supported; cross-origin frames "
              "cannot be inspected by the embedded browser and fail with a "
              "clear cross-origin error. Use Switch_to_Parent_Frame to leave "
              "one level, or Switch_Tab, Open_URL, or Refresh_Page to reset "
              "to the top page.",
    )

import re

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    target = ctx.res(ctx.action.get("frame"))
    if isinstance(target, str) and re.fullmatch(r"-?\d+", target.strip()):
        target = int(target.strip())
    driver.switch_to.frame(target)

ACTION = action(SPEC, run=run)
