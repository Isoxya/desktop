# -*- coding: utf-8 -*-
"""Screenshots of the visible AI browser tab."""

import os
import json
import tempfile
import time

from webstudio.browser.ai.bridge import evaluate, pump
from webstudio.browser.ai.common import (
    BrowserToolError, _assert_prepared_target,
)
from webstudio.browser.ai.target import frame_path, selected_target
from webstudio.browser.builtin.common import WebKit


def _screenshot_dir(window):
    directory = getattr(window, "_ws_ai_screenshot_dir", None)
    if not directory:
        directory = tempfile.mkdtemp(prefix="webstudio-ai-screenshots-")
        try:
            window._ws_ai_screenshot_dir = directory
        except Exception:
            pass
    os.makedirs(directory, exist_ok=True)
    return directory


def _next_path(window):
    directory = _screenshot_dir(window)
    counter = int(getattr(window, "_ws_ai_screenshot_seq", 0) or 0) + 1
    try:
        window._ws_ai_screenshot_seq = counter
    except Exception:
        pass
    return os.path.join(directory, "screenshot-%03d.png" % counter)


def _capture_texture(view, region, timeout=15.0):
    if WebKit is None or not hasattr(view, "get_snapshot"):
        raise BrowserToolError(
            "Screenshots are not supported by this WebKitGTK build.")
    state = {}

    def callback(source, result, data=None):
        try:
            state["texture"] = view.get_snapshot_finish(result)
        except Exception as exc:
            state["error"] = exc

    view.get_snapshot(region, WebKit.SnapshotOptions.NONE, None,
                      callback, None)
    deadline = time.monotonic() + timeout
    while "texture" not in state and "error" not in state:
        if time.monotonic() > deadline:
            raise BrowserToolError(
                "Timed out after %.0fs while taking a screenshot." % timeout)
        pump(0.05)
    if "error" in state:
        raise BrowserToolError(
            "The screenshot failed: %s"
            % (getattr(state["error"], "message", state["error"]),))
    return state["texture"]


def screenshot(window, arguments, prepared=None):
    target = selected_target(window)
    _assert_prepared_target(target, prepared)
    selector = str(arguments.get("selector") or "").strip()
    if selector:
        # Bring the requested element into view.  The capture is the visible
        # viewport; the element rectangle is returned so the model can reason
        # about what it sees.
        body = (
            "var A = {by: __BY__, sel: __SEL__};\n"
            "var els = wsAll(document, document, A.by, A.sel);\n"
            "if (els.length !== 1) wsErr('invalidSelector',\n"
            "    'The selector matches ' + els.length + ' elements; it must "
            "match exactly one.');\n"
            "try { els[0].scrollIntoView({block: 'center', inline: 'center'}); }\n"
            "catch (e) { els[0].scrollIntoView(); }\n"
            "return {ok: {element: wsDescribe(els[0], true, true)}};"
        )
        from webstudio.browser.ai.page import _selector_by
        body = body.replace("__BY__", json.dumps(_selector_by(
            arguments.get("selector_type") or "css"))).replace(
                "__SEL__", json.dumps(selector))
        describe = evaluate(
            target.view, body, timeout=8.0, label="the screenshot element",
            frame_path=frame_path(target))
        describe = describe if isinstance(describe, dict) else {}
    else:
        describe = {}

    region_name = str(arguments.get("region") or "visible").strip().lower()
    full = region_name in ("full", "full_page", "full-page", "page",
                           "document")
    if getattr(target.view, "IS_WEBVIEW2", False):
        path = _next_path(window)
        try:
            info = target.view.capture_screenshot(path, full=full)
        except Exception as exc:
            raise BrowserToolError(
                "The screenshot failed: %s"
                % (str(exc).strip() or exc)) from exc
        result = {
            "path": info.get("path", path),
            "region": "full" if full else "visible",
            "width": int(info.get("width") or 0),
            "height": int(info.get("height") or 0),
            "tab": {
                "id": target.tab_id,
                "title": target.page.get_title() if target.page else "",
            },
            "frame_path": frame_path(target),
        }
        if describe.get("element"):
            result["element"] = describe["element"]
        return result
    region = (WebKit.SnapshotRegion.FULL_DOCUMENT if full
              else WebKit.SnapshotRegion.VISIBLE)
    texture = _capture_texture(target.view, region)
    path = _next_path(window)
    save = getattr(texture, "save_to_png", None)
    if not callable(save):
        raise BrowserToolError(
            "This WebKitGTK build cannot export screenshots to PNG.")
    if not save(path):
        raise BrowserToolError("The screenshot could not be saved.")
    result = {
        "path": path,
        "region": "full" if full else "visible",
        "width": int(texture.get_width() or 0),
        "height": int(texture.get_height() or 0),
        "tab": {
            "id": target.tab_id,
            "title": target.page.get_title() if target.page else "",
        },
        "frame_path": frame_path(target),
    }
    if describe.get("element"):
        result["element"] = describe["element"]
    return result
