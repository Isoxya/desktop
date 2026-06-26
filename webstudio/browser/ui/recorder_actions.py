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
    """Return ``(dict_or_None, text)`` from a script-message string.

    A WebKit script message is normally JSON text.  A few WebKit versions hand
    back the JSON text as a quoted string, so decode one extra layer.  Anything
    that is not an object is left as text for the legacy raw-locator path.
    """
    text = str(raw or "")
    if not text:
        return None, text
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return None, text
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except (TypeError, ValueError):
            return None, data
    if isinstance(data, dict):
        return data, text
    return None, text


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
    """Selenium accepts a frame name/id or an index; prefer a useful name."""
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


def parse_recorded_event(raw):
    """Decode one recorder message, or ``None`` when it is not an object."""
    data, _text = decode_json_object(raw)
    return data


def parse_eyedropper_payload(raw, default_method=DEFAULT_SELECTOR):
    """Return ``(locator, method, frame_path)`` from new or legacy messages."""
    data, text = decode_json_object(raw)
    if data is None:
        return text, default_method, []
    locator = data.get("locator")
    if locator is None:
        locator = data.get("selector", "")
    method = data.get("by") or data.get("method") or default_method
    return (
        str(locator or ""),
        str(method or default_method),
        normalize_frame_path(data.get("frame_path")),
    )
