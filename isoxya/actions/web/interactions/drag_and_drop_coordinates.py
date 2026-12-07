# -*- coding: utf-8 -*-
"""The Drag_and_Drop_Coordinates action: drag between viewport points."""

from isoxya.actions.spec import ActionSpec, Param, ParamType
from isoxya.actions.registry import action


SPEC = ActionSpec(
    "Drag_and_Drop_Coordinates", "Browser - hard actions",
    "Drag from one exact viewport coordinate onto another without finding "
    "source or target elements first.",
    (
        Param("source_x", "Source X", ParamType.NUMBER, default=0,
              placeholder="320",
              help="Horizontal pixel position where the drag starts, measured "
                   "from the left edge of the current page viewport or frame."),
        Param("source_y", "Source Y", ParamType.NUMBER, default=0,
              placeholder="240",
              help="Vertical pixel position where the drag starts, measured "
                   "from the top edge of the current page viewport or frame."),
        Param("target_x", "Target X", ParamType.NUMBER, default=0,
              placeholder="760",
              help="Horizontal pixel position where the drag ends, measured "
                   "from the left edge of the current page viewport or frame."),
        Param("target_y", "Target Y", ParamType.NUMBER, default=0,
              placeholder="420",
              help="Vertical pixel position where the drag ends, measured "
                   "from the top edge of the current page viewport or frame."),
        Param("delay", "Delay (seconds)", ParamType.NUMBER, default=2,
              placeholder="2",
              help="Seconds to wait before starting the drag. Use 0 to drag "
                   "immediately."),
    ),
    catalog_summary="Drag between viewport coordinates",
    notes="The drag uses synthetic mouse, pointer, and HTML5 drag events at "
          "the points; the page is not scrolled. HTML5 pages that require "
          "native drag data may not respond, in which case use "
          "Execute_JavaScript. Use Switch_to_Frame first for iframe content. "
          "No result is stored.",
)

from isoxya.actions.runtime.browser import (
    parse_point_xy, require_driver, wait_for_hard_action,
)


_DRAG_SCRIPT = """
var sx = arguments[0], sy = arguments[1];
var tx = arguments[2], ty = arguments[3];
var source = wsNodeAt(document, sx, sy);
var target = wsNodeAt(document, tx, ty);
var hover = ['pointerover', 'mouseover', 'pointermove', 'mousemove'];
wsMouse(source, hover, {at: {x: sx, y: sy}, scroll: false, button: 0});
wsMouse(source, ['pointerdown', 'mousedown'],
        {at: {x: sx, y: sy}, scroll: false, button: 0});
wsMouse(source, ['pointermove', 'mousemove'],
        {at: {x: sx + (tx - sx) * 0.4, y: sy + (ty - sy) * 0.4},
         scroll: false, button: 0, hold: true});
var transfer = null;
try { transfer = new DataTransfer(); } catch (e) {}
function dragAt(node, type, x, y) {
    if (!transfer) return;
    var view = node.ownerDocument.defaultView;
    var init = {bubbles: true, cancelable: true, view: view,
                clientX: x, clientY: y, screenX: x, screenY: y,
                dataTransfer: transfer};
    try { node.dispatchEvent(new DragEvent(type, init)); }
    catch (e) {
        try { node.dispatchEvent(new MouseEvent(type, init)); } catch (e2) {}
    }
}
dragAt(source, 'dragstart', sx, sy);
wsMouse(target, ['pointermove', 'mousemove'],
        {at: {x: tx, y: ty}, scroll: false, button: 0, hold: true});
dragAt(target, 'dragenter', tx, ty);
dragAt(target, 'dragover', tx, ty);
dragAt(target, 'drop', tx, ty);
dragAt(source, 'dragend', sx, sy);
wsMouse(target, ['pointerup', 'mouseup'],
        {at: {x: tx, y: ty}, scroll: false, button: 0});
return {ok: true, source_x: sx, source_y: sy, target_x: tx, target_y: ty};
"""


def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    sx, sy = parse_point_xy(ctx, "source_x", "source_y")
    tx, ty = parse_point_xy(ctx, "target_x", "target_y")
    wait_for_hard_action(ctx, driver)
    driver.execute_script(_DRAG_SCRIPT, sx, sy, tx, ty)


ACTION = action(SPEC, run=run)
