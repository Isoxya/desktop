# -*- coding: utf-8 -*-
"""The Scroll_by_Pixels action: its catalog entry and settings."""

from isoxya.actions.spec import (
    ActionSpec, Param, ParamType,
)
from isoxya.actions.registry import action

SPEC = ActionSpec(
        "Scroll_by_Pixels", "Browser - hard actions",
        "Scroll the active page viewport by a horizontal and vertical pixel "
        "offset. Positive values move right and down; negative values move "
        "left and up.",
        (
            Param("x", "Scroll X", ParamType.NUMBER, default=0,
                  placeholder="0",
                  help="Horizontal pixels to scroll. Positive values move "
                       "right and negative values move left. An @variable "
                       "holding a number is accepted."),
            Param("y", "Scroll Y", ParamType.NUMBER, default=0,
                  placeholder="500",
                  help="Vertical pixels to scroll. Positive values move down "
                       "and negative values move up. An @variable holding a "
                       "number is accepted."),
            Param("delay", "Delay (seconds)", ParamType.NUMBER, default=2,
                  placeholder="2",
                  help="Seconds to wait before scrolling. Use 0 to scroll "
                       "immediately."),
        ),
        catalog_summary="Scroll the page by pixels",
        notes="Scrolls the window viewport, not a scrollable inner element. It "
              "returns immediately and does not wait for lazy-loaded content; "
              "add Wait_for_Element_Visible when more content should appear. "
              "Use Scroll_to_Element to bring a known element into view. "
              "No result is stored.",
    )

from isoxya.actions.runtime.browser import (
    parse_coordinate, require_driver, wait_for_hard_action,
)

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    x = parse_coordinate(
        ctx.res(ctx.action.get("x", 0)), "Scroll X", allow_negative=True)
    y = parse_coordinate(
        ctx.res(ctx.action.get("y", 0)), "Scroll Y", allow_negative=True)
    wait_for_hard_action(ctx, driver)
    driver.execute_script(
        "window.scrollBy(arguments[0], arguments[1]);", x, y)

ACTION = action(SPEC, run=run)
