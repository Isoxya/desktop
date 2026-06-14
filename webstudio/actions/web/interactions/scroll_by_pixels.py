# -*- coding: utf-8 -*-
"""The Scroll_by_Pixels action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Scroll_by_Pixels", "Browser - Page Interactions",
        "Scroll the active page viewport by a horizontal and vertical pixel "
        "offset. Positive values move right and down; negative values move "
        "left and up.",
        (
            Param("offset", "Scroll Amount X, Y", ParamType.COORDINATES,
                  placeholder="0, 500",
                  help="Two numbers in pixels as x, y. A comma, x, or space "
                       "may separate them. Positive y scrolls down and "
                       "negative y scrolls up; positive x scrolls right. An "
                       "@variable holding a pair is accepted."),
        ),
        catalog_summary="Scroll the page by pixels",
        notes="Scrolls the window viewport, not a scrollable inner element. It "
              "returns immediately and does not wait for lazy-loaded content; "
              "add Wait_for_Element_Visible when more content should appear. "
              "Use Scroll_to_Element to bring a known element into view. "
              "No result is stored.",
    )

from webstudio.actions.runtime.browser import parse_pair, require_driver

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    x, y = parse_pair(ctx.res(ctx.action.get("offset")))
    driver.execute_script(
        "window.scrollBy(arguments[0], arguments[1]);", x, y)

ACTION = action(SPEC, run=run)
