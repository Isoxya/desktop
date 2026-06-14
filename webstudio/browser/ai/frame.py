# -*- coding: utf-8 -*-
"""Switching the AI's working context into and out of iframes."""

import json

from webstudio.browser.ai.bridge import evaluate
from webstudio.browser.ai.common import (
    BrowserToolError, _assert_prepared_target,
)
from webstudio.browser.ai.page import _selector_by
from webstudio.browser.ai.target import (
    frame_path, page_state, selected_target, set_frame_path, target_state,
)

_MAX_FRAMES = 50

_FRAME_BODY = r"""
var A = __ARGS__;
var frames = document.querySelectorAll('iframe, frame');
if (A.list) {
    var listed = [];
    for (var i = 0; i < frames.length && i < A.max_frames; i++) {
        var f = frames[i];
        listed.push({
            index: i,
            name: String(f.name || ''),
            id: String(f.id || ''),
            src: String(f.getAttribute('src') || ''),
            title: String(f.getAttribute('title') || '')
        });
    }
    return {ok: {frames: listed, frame_count: frames.length,
                 frame_path: A.path}};
}
var frame = null;
if (A.selector) {
    var els = wsAll(document, document, A.by, A.selector);
    if (els.length !== 1)
        wsErr('invalidSelector', 'The selector matches ' + els.length
               + ' elements; it must match exactly one frame.');
    frame = els[0];
} else if (A.name) {
    for (var j = 0; j < frames.length; j++) {
        if (frames[j].name === A.name || frames[j].id === A.name) {
            frame = frames[j];
            break;
        }
    }
    if (!frame) wsErr('noSuchFrame', 'No frame is named "' + A.name + '".');
} else {
    if (!(A.index >= 0 && A.index < frames.length))
        wsErr('noSuchFrame', 'There is no frame at index ' + A.index + '.');
    frame = frames[A.index];
}
var tag = String(frame.tagName || '').toLowerCase();
if (tag !== 'iframe' && tag !== 'frame')
    wsErr('noSuchFrame', 'The selected element is not an iframe or frame.');
var idx = -1;
for (var k = 0; k < frames.length; k++) {
    if (frames[k] === frame) { idx = k; break; }
}
if (idx < 0) wsErr('noSuchFrame', 'The selected frame is no longer present.');
return {ok: {
    index: idx,
    name: String(frame.name || ''),
    id: String(frame.id || ''),
    src: String(frame.getAttribute('src') || ''),
    title: String(frame.getAttribute('title') || ''),
    frame_count: frames.length,
    frame_path: A.path.concat([idx])
}};
"""

_INFO_BODY = (
    "var __w = document.defaultView || window;\n"
    "return {ok: {url: String(document.location.href || ''),\n"
    "             title: String(document.title || ''),\n"
    "             ready_state: String(document.readyState || ''),\n"
    "             frame_count: document.querySelectorAll('iframe, frame').length}};"
)


def _frame_body(arguments, path):
    spec = {
        "list": bool(arguments.get("_list")),
        "selector": str(arguments.get("selector") or ""),
        "by": "css selector",
        "name": str(arguments.get("name") or ""),
        "index": -1,
        "path": list(path),
        "max_frames": _MAX_FRAMES,
    }
    if spec["selector"]:
        spec["by"] = _selector_by(
            arguments.get("selector_type") or "css")
    if arguments.get("index") not in (None, ""):
        try:
            spec["index"] = int(arguments.get("index"))
        except (TypeError, ValueError):
            raise BrowserToolError("frame index must be a whole number.")
    return _FRAME_BODY.replace("__ARGS__", json.dumps(spec))


def _frame_info(target, path):
    result = evaluate(
        target.view, _INFO_BODY, timeout=8.0, label="the frame",
        frame_path=path)
    return result if isinstance(result, dict) else {}


def _validate_path(target, path):
    try:
        info = _frame_info(target, path)
    except BrowserToolError as exc:
        raise BrowserToolError(
            "The frame could not be opened: %s" % (str(exc).strip() or exc))
    return info


def frame_action(window, arguments, prepared=None):
    """List, enter, leave, or return to the top page's frames."""
    target = selected_target(window)
    _assert_prepared_target(target, prepared)
    op = str(arguments.get("op") or "switch").strip().lower()
    path = frame_path(target)

    if op == "list":
        result = evaluate(
            target.view, _frame_body({"op": "list", "_list": True}, path),
            timeout=8.0, label="the frames")
        result = result if isinstance(result, dict) else {}
        result["frame_path"] = path
        result["tab"] = target_state(target)
        result["page"] = page_state(target)
        return result

    if op == "main":
        new_path = []
    elif op == "parent":
        if not path:
            raise BrowserToolError("The AI is already on the top page.")
        new_path = path[:-1]
    elif op == "switch":
        spec = dict(arguments)
        if not any(spec.get(key) not in (None, "")
                   for key in ("selector", "index", "name")):
            raise BrowserToolError(
                "browser_frame_action with op=\"switch\" needs selector, "
                "index, or name. Use op=\"list\" to see the frames.")
        result = evaluate(
            target.view, _frame_body(spec, path), timeout=8.0,
            label="the frame")
        result = result if isinstance(result, dict) else {}
        new_path = result.get("frame_path")
        if not isinstance(new_path, list) or not new_path:
            raise BrowserToolError("The frame path could not be resolved.")
        info = _validate_path(target, new_path)
        set_frame_path(target, new_path)
        result["frame_url"] = info.get("url")
        result["frame_title"] = info.get("title")
        result["frame_path"] = new_path
        result["tab"] = target_state(target)
        result["page"] = page_state(target)
        return result
    else:
        raise BrowserToolError(
            "browser_frame_action needs op to be switch, parent, main, or "
            "list.")

    info = _validate_path(target, new_path)
    set_frame_path(target, new_path)
    return {
        "frame_path": new_path,
        "frame_url": info.get("url"),
        "frame_title": info.get("title"),
        "ready_state": info.get("ready_state"),
        "tab": target_state(target),
        "page": page_state(target),
    }
