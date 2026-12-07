# -*- coding: utf-8 -*-
"""The Click_Coordinates action: a direct click at a viewport point."""

from isoxya.actions.spec import ActionSpec, Param, ParamType
from isoxya.actions.registry import action


SPEC = ActionSpec(
    "Click_Coordinates", "Browser - hard actions",
    "Click the page at an exact viewport coordinate without finding an "
    "element first. Choose a left or right mouse button.",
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
                   "accepted. The page is not scrolled first."),
        Param("button", "Mouse Button", ParamType.SELECT,
              options=("Left", "Right"), default="Left",
              option_labels={"Left": "Left click", "Right": "Right click"},
              help="Left sends an ordinary click. Right sends a context-menu "
                   "click. The browser's native menu is outside the page and "
                   "is not opened."),
        Param("delay", "Delay (seconds)", ParamType.NUMBER, default=2,
              placeholder="2",
              help="Seconds to wait before clicking. Use 0 to click "
                   "immediately."),
    ),
    catalog_summary="Click at viewport coordinates",
    notes="The click is dispatched to the topmost element at the point in "
          "the current viewport or frame; nothing is scrolled into view. Use "
          "Switch_to_Frame first when the point belongs to an iframe. A "
          "missing element at the point falls back to the page body, so "
          "verify the result with a wait or extraction action. No result is "
          "stored.",
)

from isoxya.actions.runtime.browser import (
    CLICK_SEQUENCE, CONTEXT_SEQUENCE, parse_point_xy, require_driver,
    wait_for_hard_action,
)


def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    x, y = parse_point_xy(ctx)
    button_name = str(ctx.res(ctx.action.get("button", "Left"))).strip().lower()
    if button_name not in ("left", "right"):
        raise ValueError(
            f"Mouse button must be Left or Right, got '{button_name}'")
    button = 2 if button_name == "right" else 0
    sequence = CONTEXT_SEQUENCE if button else CLICK_SEQUENCE
    wait_for_hard_action(ctx, driver)
    driver.execute_script(
        "var x = arguments[0], y = arguments[1];\n"
        "var button = arguments[2], sequence = arguments[3];\n"
        "var node = wsMouseAt(document, x, y, sequence, "
        "{button: button, focus: button === 0});\n"
        "return {ok: !!node, x: x, y: y};",
        x, y, button, list(sequence))


ACTION = action(SPEC, run=run)
