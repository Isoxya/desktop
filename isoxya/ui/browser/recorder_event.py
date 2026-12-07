# -*- coding: utf-8 -*-
"""Turn a recorded page event into the action it describes."""


def recorded_point(data):
    """The viewport point carried by a recorder event, or ``None``."""
    try:
        return (int(round(float(data.get("x")))),
                int(round(float(data.get("y")))))
    except (TypeError, ValueError):
        return None


def recorded_action_for_event(data, coordinate_mode, drag_source=None):
    """Build the action for one event and the drag state after it.

    Returns ``(action, message, drag_source)``.  ``action`` is ``None`` when
    the event is only bookkeeping (a drag start) or cannot be recorded.
    """
    ev_type = data.get("type")
    by_method = data.get("by", "XPath")
    selector = data.get("selector", "")
    frame_path = data.get("frame_path") or []
    point = recorded_point(data)
    action_obj = None
    message = None

    if ev_type == "click":
        if coordinate_mode:
            if data.get("button", 0) != 0 or point is None:
                return None, None, drag_source
            x, y = point
            action_obj = {
                "name": "Click_Coordinates",
                "x": x,
                "y": y,
                "button": "Left",
                "children": None,
                "collapsed": False
            }
            message = f"Recorded left click at ({x}, {y})"
        else:
            action_obj = {
                "name": "Press_Element",
                "locator_strategy": by_method,
                "locator_value": selector,
                "children": None,
                "collapsed": False
            }
            message = f"Recorded click on {selector}"

    elif ev_type == "type":
        val = data.get("value", "")
        if coordinate_mode:
            if not val:
                return None, None, drag_source
            action_obj = {
                "name": "Press_Keys",
                "keys": val,
                "send_as": "Text",
                "children": None,
                "collapsed": False
            }
            message = "Recorded typing"
        else:
            action_obj = {
                "name": "Type_Text",
                "locator_strategy": by_method,
                "locator_value": selector,
                "text": val,
                "children": None,
                "collapsed": False
            }
            message = f"Recorded typing into {selector}"

    elif ev_type == "keytext":
        if not coordinate_mode:
            return None, None, drag_source
        val = data.get("value", "")
        if not val:
            return None, None, drag_source
        action_obj = {
            "name": "Press_Keys",
            "keys": val,
            "send_as": "Text",
            "children": None,
            "collapsed": False
        }
        message = "Recorded typing"

    elif ev_type == "keypress":
        key_name = data.get("key", "ENTER")
        if coordinate_mode:
            action_obj = {
                "name": "Press_Keys",
                "keys": key_name,
                "send_as": "Key name",
                "children": None,
                "collapsed": False
            }
            message = f"Recorded key press ({key_name})"
        else:
            action_obj = {
                "name": "Press_Key",
                "locator_strategy": by_method,
                "locator_value": selector,
                "key": key_name,
                "children": None,
                "collapsed": False
            }
            message = f"Recorded key press ({key_name}) on {selector}"

    elif ev_type in ("select", "check", "fileinput"):
        if coordinate_mode:
            return None, None, drag_source
        if ev_type == "select":
            val = data.get("value", "")
            action_obj = {
                "name": "Select_Dropdown_Option",
                "locator_strategy": by_method,
                "locator_value": selector,
                "option": val,
                "children": None,
                "collapsed": False
            }
            message = (f"Recorded dropdown option selection on "
                       f"{selector}")
        elif ev_type == "check":
            action_obj = {
                "name": "Check_Box",
                "locator_strategy": by_method,
                "locator_value": selector,
                "children": None,
                "collapsed": False
            }
            message = f"Recorded checkbox toggle on {selector}"
        else:
            action_obj = {
                "name": "Upload_File",
                "locator_strategy": by_method,
                "locator_value": selector,
                "file": "@upload_file",
                "children": None,
                "collapsed": False
            }
            message = f"Recorded file input on {selector}"

    elif ev_type == "scroll":
        sx = int(data.get("dx", 0))
        sy = int(data.get("dy", 0))
        if not (sx or sy):
            return None, None, drag_source
        action_obj = {
            "name": "Scroll_by_Pixels",
            "x": sx,
            "y": sy,
            "children": None,
            "collapsed": False
        }
        message = f"Recorded scroll by ({sx}, {sy})"

    elif ev_type == "dblclick":
        if coordinate_mode:
            # The two mousedown events already became two clicks.
            return None, None, drag_source
        action_obj = {
            "name": "Double_Click_Element",
            "locator_strategy": by_method,
            "locator_value": selector,
            "children": None,
            "collapsed": False
        }
        message = f"Recorded double-click on {selector}"

    elif ev_type == "contextmenu":
        if coordinate_mode:
            if point is None:
                return None, None, drag_source
            x, y = point
            action_obj = {
                "name": "Click_Coordinates",
                "x": x,
                "y": y,
                "button": "Right",
                "children": None,
                "collapsed": False
            }
            message = f"Recorded right click at ({x}, {y})"
        else:
            action_obj = {
                "name": "Right_Click_Element",
                "locator_strategy": by_method,
                "locator_value": selector,
                "children": None,
                "collapsed": False
            }
            message = f"Recorded right-click on {selector}"

    elif ev_type == "hover":
        if coordinate_mode:
            if point is None:
                return None, None, drag_source
            x, y = point
            action_obj = {
                "name": "Hover_Coordinates",
                "x": x,
                "y": y,
                "children": None,
                "collapsed": False
            }
            message = f"Recorded hover at ({x}, {y})"
        else:
            action_obj = {
                "name": "Hover_Over_Element",
                "locator_strategy": by_method,
                "locator_value": selector,
                "children": None,
                "collapsed": False
            }
            message = f"Recorded hover over {selector}"

    elif ev_type == "dragstart":
        # Remember the drag source; the matching ``drop`` event completes
        # the drag-and-drop action.
        drag_source = {
            "locator": selector,
            "strategy": by_method,
            "x": point[0] if point else None,
            "y": point[1] if point else None,
            "frame_path": frame_path,
        }
        return None, None, drag_source

    elif ev_type == "drop":
        source = drag_source
        if coordinate_mode:
            if (not source or point is None
                    or source.get("x") is None
                    or source.get("y") is None):
                return None, None, None
            sx, sy = source["x"], source["y"]
            tx, ty = point
            action_obj = {
                "name": "Drag_and_Drop_Coordinates",
                "source_x": sx,
                "source_y": sy,
                "target_x": tx,
                "target_y": ty,
                "children": None,
                "collapsed": False
            }
            message = (f"Recorded drag from ({sx}, {sy}) "
                       f"to ({tx}, {ty})")
        elif source:
            action_obj = {
                "name": "Drag_and_Drop_Element",
                "source_strategy": source["strategy"],
                "source_value": source["locator"],
                "target_strategy": by_method,
                "target_value": selector,
                "children": None,
                "collapsed": False
            }
            message = (f"Recorded drag from {source['locator']} "
                       f"to {selector}")
        drag_source = None

    return action_obj, message, drag_source
