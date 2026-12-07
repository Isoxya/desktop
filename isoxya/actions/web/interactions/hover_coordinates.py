# -*- coding: utf-8 -*-
"""The Hover_Coordinates action: move the pointer to a viewport point."""

from isoxya.actions.spec import ActionSpec, Param, ParamType
from isoxya.actions.registry import action


SPEC = ActionSpec(
    "Hover_Coordinates", "Browser - hard actions",
    "Move the simulated mouse pointer over an exact viewport coordinate. The "
    "topmost element at that point receives hover events without scrolling.",
    (
        Param("x", "X Coordinate", ParamType.NUMBER, default=0,
              placeholder="640",
              help="Horizontal pixel position from the left edge of the "
                   "current page viewport or frame. An @variable holding a "
                   "number is accepted."),
        Param("y", "Y Coordinate", ParamType.NUMBER, default=0,
              placeholder="360",
              help="Vertical pixel position from the top edge of the current "
                   "page viewport or frame. An @variable holding a number is "
                   "accepted."),
        Param("delay", "Delay (seconds)", ParamType.NUMBER, default=2,
              placeholder="2",
              help="Seconds to wait before moving the pointer. Use 0 to "
                   "hover immediately."),
    ),
    catalog_summary="Hover at viewport coordinates",
    notes="Dispatches pointerover, mouseover, pointermove, and mousemove to "
          "the element at the point. Synthetic browser events do not set a "
          "native CSS :hover state in every rendering engine, so page code "
          "listening for mouse events is more reliable than visual hover "
          "styles. Use Switch_to_Frame first for iframe content. No result is "
          "stored.",
)

from isoxya.actions.runtime.browser import (
    HOVER_SEQUENCE, parse_point_xy, require_driver, wait_for_hard_action,
)


def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    x, y = parse_point_xy(ctx)
    wait_for_hard_action(ctx, driver)
    driver.execute_script(
        "var x = arguments[0], y = arguments[1], sequence = arguments[2];\n"
        "var node = wsMouseAt(document, x, y, sequence, {button: 0});\n"
        "return {ok: !!node, x: x, y: y};",
        x, y, list(HOVER_SEQUENCE))


ACTION = action(SPEC, run=run)
