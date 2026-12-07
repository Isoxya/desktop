# -*- coding: utf-8 -*-
"""Turn recorder/eyedropper messages into action dictionaries.

The page script reports the frame path for every event.  Actions run from the
top document, so an event inside an iframe needs ``Switch_to_Frame`` before it
and ``Switch_to_Parent_Frame`` afterwards.  Keeping that translation here makes
it testable without GTK or WebKit.
"""

import json
import re

DEFAULT_SELECTOR = "XPath"
MAX_FRAME_DEPTH = 20
_NUMERIC = re.compile(r"-?\d+")


def decode_json_object(raw):
    """Return a dictionary from a script-message string, or ``None``.

    A WebKit script message is normally JSON text.  A few WebKit versions hand
    back the JSON text as a quoted string, so decode one extra layer.
    """
    text = str(raw or "")
    if not text:
        return None
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return None
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except (TypeError, ValueError):
            return None
    return data if isinstance(data, dict) else None


def normalize_frame_path(value):
    """Keep only usable ``{index, name}`` frame steps."""
    if not isinstance(value, (list, tuple)):
        return []
    path = []
    for step in value[:MAX_FRAME_DEPTH]:
        if not isinstance(step, dict):
            continue
        name = step.get("name")
        if not isinstance(name, str):
            name = ""
        name = name.strip()
        try:
            index = int(step.get("index"))
        except (TypeError, ValueError):
            index = -1
        if not name and index < 0:
            continue
        path.append({"index": index, "name": name})
    return path


def frame_target(step):
    """Accept a frame name/id or an index; prefer a useful name."""
    name = str(step.get("name") or "").strip()
    index = step.get("index")
    if name and not _NUMERIC.fullmatch(name):
        return name
    if isinstance(index, int) and index >= 0:
        return str(index)
    return name


def format_frame_path(value):
    """Human-readable ``0 > checkout`` for logs and toasts."""
    return " > ".join(
        target for target in (frame_target(step)
                              for step in normalize_frame_path(value))
        if target
    )


def frame_switch_actions(value, enter=True):
    """Actions that move the driver into or out of the reported frame path."""
    targets = [target for target in (frame_target(step)
                                     for step in normalize_frame_path(value))
               if target]
    if enter:
        return [
            {"name": "Switch_to_Frame", "frame": target,
             "children": None, "collapsed": False}
            for target in targets
        ]
    return [
        {"name": "Switch_to_Parent_Frame",
         "children": None, "collapsed": False}
        for _target in targets
    ]


def wrap_action_with_frame(action, frame_path):
    """Bracket an element action with the frame switches it needs."""
    return (
        frame_switch_actions(frame_path, enter=True)
        + [action]
        + frame_switch_actions(frame_path, enter=False)
    )


def flatten_actions(items):
    """Flatten recorded actions, including frame-wrapped action lists."""
    flat = []
    for item in items or []:
        if isinstance(item, (list, tuple)):
            flat.extend(flatten_actions(item))
        elif isinstance(item, dict):
            flat.append(item)
    return flat


def drop_empty_frame_switches(actions):
    """Remove frame switches that no recorded action remains between.

    Every recorded event is wrapped in ``Switch_to_Frame`` and
    ``Switch_to_Parent_Frame`` actions.  If the event itself is filtered out by
    a recorder preference, such as an ignored hover, the wrapper is left with
    nothing to do.  Collapse adjacent enter/exit pairs repeatedly so nested
    empty frames disappear too, while a recorded action between them keeps the
    whole path.
    """
    remaining = list(actions or [])
    while True:
        cleaned = []
        index = 0
        removed = False
        while index < len(remaining):
            current = remaining[index]
            following = (
                remaining[index + 1] if index + 1 < len(remaining) else None)
            if (isinstance(current, dict)
                    and current.get("name") == "Switch_to_Frame"
                    and isinstance(following, dict)
                    and following.get("name") == "Switch_to_Parent_Frame"):
                index += 2
                removed = True
                continue
            cleaned.append(current)
            index += 1
        if not removed:
            return cleaned
        remaining = cleaned


def parse_recorded_event(raw):
    """Decode one recorder message, or ``None`` when it is not an object."""
    return decode_json_object(raw)


def parse_eyedropper_payload(raw, default_method=DEFAULT_SELECTOR):
    """Return ``(locator, method, frame_path)`` from an eyedropper message."""
    data = decode_json_object(raw)
    if data is None:
        return "", default_method, []
    return (
        str(data.get("locator") or ""),
        str(data.get("by") or default_method),
        normalize_frame_path(data.get("frame_path")),
    )


def _coordinate_axis(value, default_axis="X"):
    axis = str(value or default_axis or "X").strip().upper()
    return axis if axis in ("X", "Y") else "X"


def parse_coordinate_pick_payload(raw, default_axis="X"):
    """Return ``(x, y, axis, frame_path)`` from a coordinate picker message.

    ``None`` means the payload was not a usable coordinate report.  Coordinates
    are rounded to whole viewport pixels, matching the recorded point format.
    """
    data = decode_json_object(raw)
    if data is None:
        return None
    try:
        x = int(round(float(data.get("x"))))
        y = int(round(float(data.get("y"))))
    except (TypeError, ValueError):
        return None
    axis = _coordinate_axis(data.get("axis"), default_axis)
    return x, y, axis, normalize_frame_path(data.get("frame_path"))


def parse_coordinate_axis_payload(raw):
    """Return ``"X"`` or ``"Y"`` for a coordinate picker shortcut message."""
    data = decode_json_object(raw)
    if data is None or str(data.get("type") or "") != "axis":
        return None
    axis = str(data.get("axis") or "").strip().upper()
    return axis if axis in ("X", "Y") else None


def parse_coordinate_move_payload(raw, default_axis="X"):
    """Return ``(x, y, axis, width, height)`` from a pointer move message.

    Move reports let the native browser overlay draw its crosshair before the
    click that copies a coordinate.  They use the same ``coordinateHandler``
    bridge as click reports, distinguished by ``"type": "move"``.
    """
    data = decode_json_object(raw)
    if data is None or str(data.get("type") or "") != "move":
        return None
    try:
        x = int(round(float(data.get("x"))))
        y = int(round(float(data.get("y"))))
    except (TypeError, ValueError):
        return None
    dimensions = []
    for key in ("viewport_width", "viewport_height"):
        try:
            dimensions.append(float(data.get(key) or 0.0))
        except (TypeError, ValueError):
            dimensions.append(0.0)
    return (
        x, y, _coordinate_axis(data.get("axis"), default_axis),
        dimensions[0], dimensions[1],
    )
