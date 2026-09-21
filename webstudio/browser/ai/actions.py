# -*- coding: utf-8 -*-
"""Running one browser action on the visible page."""

import json
import time

from webstudio.browser.builtin import _CLICK_SEQ, _CONTEXT_SEQ, _HOVER_SEQ
from webstudio.browser.ai.bridge import evaluate, pump
from webstudio.browser.ai.common import (
    BrowserToolError, DialogOpen, _assert_prepared_target,
)
from webstudio.browser.ai import dialog as dialog_tools
from webstudio.browser.ai import downloads as download_tools
from webstudio.browser.ai.page import _AI_HELPERS, _selector_by
from webstudio.browser.ai.target import (
    _page_loading, frame_path, page_state,
    reset_frame_path, selected_target, target_state,
)
from webstudio.browser.ai.urls import _clean_url


_KEYS = {
    "Enter": (13, "Enter"),
    "Tab": (9, "Tab"),
    "Escape": (27, "Escape"),
    "Space": (32, "Space"),
    "Backspace": (8, "Backspace"),
    "Delete": (46, "Delete"),
    "ArrowUp": (38, "ArrowUp"),
    "ArrowDown": (40, "ArrowDown"),
    "ArrowLeft": (37, "ArrowLeft"),
    "ArrowRight": (39, "ArrowRight"),
    "Home": (36, "Home"),
    "End": (35, "End"),
    "PageUp": (33, "PageUp"),
    "PageDown": (34, "PageDown"),
}

_MODIFIER_KEYS = {
    "ctrl": ("Control", "ControlLeft", 17),
    "control": ("Control", "ControlLeft", 17),
    "shift": ("Shift", "ShiftLeft", 16),
    "alt": ("Alt", "AltLeft", 18),
    "option": ("Alt", "AltLeft", 18),
    "meta": ("Meta", "MetaLeft", 91),
    "cmd": ("Meta", "MetaLeft", 91),
    "command": ("Meta", "MetaLeft", 91),
    "super": ("Meta", "MetaLeft", 91),
    "win": ("Meta", "MetaLeft", 91),
}

_MODIFIER_CANONICAL = {
    "control": "ctrl", "option": "alt", "cmd": "meta",
    "command": "meta", "super": "meta", "win": "meta",
}

def parse_key_combo(value):
    """Split ``Ctrl+Shift+Enter`` into normalized modifier names and a key."""
    text = str(value or "").strip()
    if not text:
        raise BrowserToolError("A key name is required.")
    parts = text.split("+")
    if len(parts) > 1:
        key = parts[-1].strip()
        if not key:
            raise BrowserToolError(
                "The key combination must end with a key, for example Ctrl+A.")
        modifiers = []
        for part in parts[:-1]:
            name = part.strip().lower()
            if not name:
                continue
            if name not in _MODIFIER_KEYS:
                raise BrowserToolError(
                    "Unsupported modifier \"%s\". Use Ctrl, Shift, Alt, or "
                    "Meta." % part)
            canonical = _MODIFIER_CANONICAL.get(name, name)
            if canonical not in modifiers:
                modifiers.append(canonical)
        return modifiers, key
    return [], text

def _key_info(key):
    value = str(key or "").strip()
    modifiers, value = parse_key_combo(value)
    if not value:
        raise BrowserToolError("A key name is required.")
    if value in _KEYS:
        return value, _KEYS[value][0], _KEYS[value][1], modifiers
    if len(value) == 1:
        code = ""
        if value.isascii() and value.isalpha():
            code = "Key" + value.upper()
        elif value.isascii() and value.isdigit():
            code = "Digit" + value
        try:
            key_code = ord(value.upper()[0])
        except Exception:
            key_code = ord(value[0])
        return value, key_code, code, modifiers
    raise BrowserToolError(
        "Unsupported key \"%s\". Use Enter, Tab, Escape, Space, Backspace, "
        "Delete, ArrowUp, ArrowDown, ArrowLeft, ArrowRight, Home, End, "
        "PageUp, PageDown, or a single character." % value)

def modifier_steps(modifiers, down=True):
    steps = []
    for name in modifiers or []:
        info = _MODIFIER_KEYS.get(str(name).lower())
        if info is None:
            continue
        steps.append({
            "op": "mod",
            "down": bool(down),
            "name": info[0],
            "keyCode": info[2],
            "code": info[1],
        })
    return steps

def _action_body(action):
    args = {
        "by": _selector_by(action.get("selector_type")),
        "sel": str(action.get("selector") or ""),
        "target_by": _selector_by(action.get("target_selector_type")),
        "target_sel": str(action.get("target_selector") or ""),
        "text": str(action.get("text") or ""),
        "value": str(action.get("value") or ""),
        "key": str(action.get("key") or ""),
        "key_code": int(action.get("key_code") or 0),
        "key_code_string": str(action.get("key_code_string") or ""),
        "amount": int(action.get("amount") or 0),
        "clear": bool(action.get("clear")),
        "mods": list(action.get("modifiers") or []),
        "op": str(action.get("op") or ""),
    }
    mods = {name: True for name in args["mods"]}
    resolve = (
        _AI_HELPERS + "\n"
        + "var A = " + json.dumps(args) + ";\n"
        + "var els = A.sel ? wsAll(document, document, A.by, A.sel) : [];\n"
        + "if (A.sel && els.length !== 1)\n"
        + "    wsErr('invalidSelector', 'The selector matches ' + els.length\n"
        + "           + ' elements; it must match exactly one.');\n"
        + "var el = els.length ? els[0]\n"
        + "                    : (document.activeElement || document.body);\n"
        + "if (!el) wsErr('noSuchElement', 'There is no element to act on.');\n"
    )
    if action["op"] == "click":
        body = (
            "if (wsIsFile(el)) wsErr('fileUpload', 'File inputs cannot be "
            "used by the built-in browser.');\n"
            "if (!wsVisible(el)) wsErr('notInteractable', "
            "'The element is not visible.');\n"
            "if (!wsEnabled(el)) wsErr('notInteractable', "
            "'The element is disabled.');\n"
            "wsFocus(el);\n"
            "wsMouse(el, " + json.dumps(_CLICK_SEQ)
            + ", {button: 0, mods: " + json.dumps(mods) + "});\n"
            "return {ok: {element: wsDescribe(el, true, true), "
            "clicked: true}};\n"
        )
    elif action["op"] == "hover":
        body = (
            "if (!wsVisible(el)) wsErr('notInteractable', "
            "'The element is not visible.');\n"
            "wsMouse(el, " + json.dumps(_HOVER_SEQ)
            + ", {button: 0, mods: " + json.dumps(mods) + "});\n"
            "return {ok: {element: wsDescribe(el, true, true), "
            "hovered: true}};\n"
        )
    elif action["op"] == "double_click":
        sequence = _CLICK_SEQ + _CLICK_SEQ + ["dblclick"]
        body = (
            "if (wsIsFile(el)) wsErr('fileUpload', 'File inputs cannot be "
            "used by the built-in browser.');\n"
            "if (!wsVisible(el)) wsErr('notInteractable', "
            "'The element is not visible.');\n"
            "if (!wsEnabled(el)) wsErr('notInteractable', "
            "'The element is disabled.');\n"
            "wsFocus(el);\n"
            "wsMouse(el, " + json.dumps(sequence)
            + ", {button: 0, detail: 2, mods: " + json.dumps(mods) + "});\n"
            "return {ok: {element: wsDescribe(el, true, true), "
            "double_clicked: true}};\n"
        )
    elif action["op"] == "right_click":
        body = (
            "if (wsIsFile(el)) wsErr('fileUpload', 'File inputs cannot be "
            "used by the built-in browser.');\n"
            "if (!wsVisible(el)) wsErr('notInteractable', "
            "'The element is not visible.');\n"
            "if (!wsEnabled(el)) wsErr('notInteractable', "
            "'The element is disabled.');\n"
            "wsFocus(el);\n"
            "wsMouse(el, " + json.dumps(_CONTEXT_SEQ)
            + ", {button: 2, mods: " + json.dumps(mods) + "});\n"
            "return {ok: {element: wsDescribe(el, true, true), "
            "right_clicked: true}};\n"
        )
    elif action["op"] == "type":
        body = (
            "if (wsIsFile(el)) wsErr('fileUpload', 'File inputs cannot be "
            "filled by the built-in browser.');\n"
            "if (!wsVisible(el)) wsErr('notInteractable', "
            "'The element is not visible.');\n"
            "if (!wsEditable(el)) wsErr('notInteractable', "
            "'The element cannot take text.');\n"
            "wsFocus(el);\n"
            "if (A.clear) {\n"
            "    if (el.isContentEditable) {\n"
            "        el.textContent = '';\n"
            "        try {\n"
            "            var range = document.createRange();\n"
            "            range.selectNodeContents(el);\n"
            "            range.collapse(false);\n"
            "            var sel = window.getSelection();\n"
            "            sel.removeAllRanges();\n"
            "            sel.addRange(range);\n"
            "        } catch (e) {}\n"
            "    } else wsSetValue(el, '');\n"
            "    wsFireInput(el, '', 'deleteContentBackward', true);\n"
            "}\n"
            "wsInsertText(el, A.text);\n"
            "var pw = (el.tagName || '').toLowerCase() === 'input'\n"
            "         && String(el.type || '').toLowerCase() === 'password';\n"
            "return {ok: {element: wsDescribe(el, true),\n"
            "             value: (pw ? '[redacted]'\n"
            "                     : (el.value === undefined ? null\n"
            "                        : String(el.value).slice(0, 400)))}};\n"
        )
    elif action["op"] == "select":
        body = (
            "var tag = (el.tagName || '').toLowerCase();\n"
            "if (tag !== 'select') wsErr('notInteractable', "
            "'The element is not a select control.');\n"
            "if (!wsVisible(el)) wsErr('notInteractable', "
            "'The element is not visible.');\n"
            "var want = String(A.value);\n"
            "var option = null;\n"
            "for (var i = 0; i < el.options.length; i++) {\n"
            "    var opt = el.options[i];\n"
            "    if (opt.value === want || wsNorm(opt.textContent || '') === want\n"
            "            || wsNorm(opt.label || '') === want) { option = opt; break; }\n"
            "}\n"
            "if (!option) wsErr('noSuchElement', 'No option matches \"'\n"
            "                   + want + '\".');\n"
            "if (el.multiple) { option.selected = true; }\n"
            "else { el.value = option.value; }\n"
            "wsFireInput(el, '', 'insertReplacementText', true);\n"
            "return {ok: {element: wsDescribe(el, true),\n"
            "             value: String(el.value)}};\n"
        )
    elif action["op"] == "drag":
        body = (
            "var ts = wsAll(document, document, A.target_by, A.target_sel);\n"
            "if (ts.length !== 1) wsErr('invalidSelector',\n"
            "    'The target selector matches ' + ts.length\n"
            "    + ' elements; it must match exactly one.');\n"
            "var t = ts[0];\n"
            "if (!wsVisible(el)) wsErr('notInteractable', "
            "'The drag source is not visible.');\n"
            "if (!wsVisible(t)) wsErr('notInteractable', "
            "'The drop target is not visible.');\n"
            "wsFocus(el);\n"
            "wsMouse(el, " + json.dumps(_HOVER_SEQ) + ", {button: 0});\n"
            "wsMouse(el, ['pointerdown', 'mousedown'], {button: 0});\n"
            "var ps = wsPoint(el), pt = wsPoint(t);\n"
            "var dt = null;\n"
            "try { dt = new DataTransfer(); } catch (e) {}\n"
            "function wsStep(node, frac) {\n"
            "  var at = {x: ps.x + (pt.x - ps.x) * frac,\n"
            "            y: ps.y + (pt.y - ps.y) * frac};\n"
            "  wsMouse(node, ['pointermove', 'mousemove'],\n"
            "          {button: 0, hold: true, at: at});\n"
            "}\n"
            "wsStep(el, 0.4);\n"
            "wsStep(el, 0.75);\n"
            "wsStep(t, 1.0);\n"
            "function wsDrag(node, type) {\n"
            "  if (!dt) return;\n"
            "  var view = node.ownerDocument.defaultView;\n"
            "  var init = {bubbles: true, cancelable: true, view: view,\n"
            "              clientX: pt.x, clientY: pt.y, screenX: pt.x,\n"
            "              screenY: pt.y, dataTransfer: dt};\n"
            "  try { node.dispatchEvent(new DragEvent(type, init)); }\n"
            "  catch (e) { try { node.dispatchEvent(new MouseEvent(type, init)); }"
            " catch (e2) {} }\n"
            "}\n"
            "wsDrag(el, 'dragstart');\n"
            "wsDrag(t, 'dragenter');\n"
            "wsDrag(t, 'dragover');\n"
            "wsDrag(t, 'drop');\n"
            "wsDrag(el, 'dragend');\n"
            "wsMouse(t, ['pointerup', 'mouseup'], {button: 0});\n"
            "return {ok: {source: wsDescribe(el, true, true),\n"
            "             target: wsDescribe(t, true, true), dragged: true}};\n"
        )
    elif action["op"] == "press_key":
        if args["key"] == "Space":
            key_step = {"op": "char", "ch": " ", "keyCode": 32,
                        "code": "Space"}
        elif len(args["key"]) == 1:
            key_step = {"op": "char", "ch": args["key"],
                        "keyCode": args["key_code"],
                        "code": args["key_code_string"]}
        else:
            key_step = {"op": "key", "name": args["key"],
                        "keyCode": args["key_code"],
                        "code": args["key_code_string"]}
        key_step["mods"] = mods
        steps = modifier_steps(args["mods"], down=True)
        for step in steps:
            step["mods"] = mods
        steps.append(key_step)
        up_steps = modifier_steps(list(reversed(args["mods"])), down=False)
        for step in up_steps:
            step["mods"] = mods
        steps.extend(up_steps)
        body = (
            "if (wsIsFile(el)) wsErr('fileUpload', 'File inputs cannot be "
            "used by the built-in browser.');\n"
            "wsFocus(el);\n"
            "wsPerform(el, " + json.dumps(steps) + ");\n"
        )
        if args["key"] in ("PageUp", "PageDown"):
            body += (
                "var __w = document.defaultView || window;\n"
                "__w.scrollBy(0, A.key === 'PageDown'\n"
                "    ? __w.innerHeight * 0.9\n"
                "    : -__w.innerHeight * 0.9);\n"
            )
        body += (
            "var __pw = document.defaultView || window;\n"
            "return {ok: {element: wsDescribe(el, true), key: A.key,\n"
            "             scroll_y: __pw.scrollY}};\n"
        )
    elif action["op"] == "scroll":
        body = (
            "var __w = document.defaultView || window;\n"
            "if (A.sel) { wsScroll(el); }\n"
            "else { __w.scrollBy(0, A.amount || 600); }\n"
            "return {ok: {element: A.sel ? wsDescribe(el, true) : null,\n"
            "             scroll_x: __w.scrollX, scroll_y: __w.scrollY}};\n"
        )
    else:  # pragma: no cover - validated before this point
        raise BrowserToolError("Unknown browser action \"%s\"." % action["op"])
    return resolve + body

def run_action(window, action, prepared):
    """Run one approved page action on the visible tab."""
    target = selected_target(window)
    _assert_prepared_target(target, prepared)
    op = str(action.get("op") or "")
    dialog = None
    if op == "open_url":
        url = _clean_url(action.get("url"))
        reset_frame_path(target)
        dialog_tools.arm(window, target.view)
        try:
            target.view.load_uri(url)
        except Exception as exc:
            raise BrowserToolError("Could not open that URL: %s" % exc)
        finally:
            dialog = dialog_tools.disarm(window)
        deadline = time.monotonic() + 3.0
        pump(0.25)
        while target.view.is_loading() and time.monotonic() < deadline:
            pump(0.05)
        result = {
            "element": None,
            "opened": url,
            "loading": _page_loading(target.view),
        }
    elif op == "evaluate":
        script = str(action.get("script") or "")
        if not script.strip():
            raise BrowserToolError(
                "browser_action with op=\"evaluate\" needs a script.")
        try:
            timeout = float(action.get("timeout") or 12.0)
        except (TypeError, ValueError):
            timeout = 12.0
        timeout = max(0.1, min(60.0, timeout))
        download_tools.track(window, target.view)
        dialog_tools.arm(window, target.view)
        try:
            value = evaluate(
                target.view,
                "return {ok: (function() {\n%s\n})()};" % script,
                timeout=timeout,
                label="the JavaScript expression",
                frame_path=frame_path(target))
        except DialogOpen:
            value = None
            dialog = dialog_tools.pending(window)
        finally:
            dialog_tools.disarm(window)
        result = {"value": value}
        if dialog is not None:
            result["dialog"] = dialog_tools.describe_record(dialog)
            result["blocked"] = True
    else:
        download_tools.track(window, target.view)
        dialog_tools.arm(window, target.view)
        try:
            result = evaluate(
                target.view,
                _action_body(action),
                timeout=12.0,
                label="the page action",
                frame_path=frame_path(target))
            result = result if isinstance(result, dict) else {}
            pump(0.15)
        except DialogOpen:
            result = {"op": op, "blocked": True}
            dialog = dialog_tools.pending(window)
        finally:
            dialog_tools.disarm(window)
        if dialog is not None:
            result["dialog"] = dialog_tools.describe_record(dialog)
    result["tab"] = target_state(target)
    if not result.get("blocked"):
        try:
            result["page"] = page_state(target)
        except DialogOpen:
            dialog = dialog_tools.pending(window)
            if dialog is not None:
                result["dialog"] = dialog_tools.describe_record(dialog)
                result["blocked"] = True
    return result

def selector_by(selector_type):
    return _selector_by(selector_type)

def key_info(key):
    return _key_info(key)
