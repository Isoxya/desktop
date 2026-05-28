# -*- coding: utf-8 -*-
"""Running one browser action on the visible page."""

import json
import time

from webstudio.browser.builtin import _CLICK_SEQ
from webstudio.browser.ai.bridge import evaluate, pump
from webstudio.browser.ai.common import (
    BrowserToolError, _assert_prepared_target,
)
from webstudio.browser.ai.page import _AI_HELPERS, _selector_body, _selector_by
from webstudio.browser.ai.target import (
    _page_loading, _page_url, _tab_label, page_state, selected_target,
    target_state,
)
from webstudio.browser.ai.urls import _clean_url, clean_url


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

def _key_info(key):
    value = str(key or "").strip()
    if not value:
        raise BrowserToolError("A key name is required.")
    if value in _KEYS:
        return value, _KEYS[value][0], _KEYS[value][1]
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
        return value, key_code, code
    raise BrowserToolError(
        "Unsupported key \"%s\". Use Enter, Tab, Escape, Space, Backspace, "
        "Delete, ArrowUp, ArrowDown, ArrowLeft, ArrowRight, Home, End, "
        "PageUp, PageDown, or a single character." % value)

def _action_body(action):
    args = {
        "by": _selector_by(action.get("selector_type")),
        "sel": str(action.get("selector") or ""),
        "text": str(action.get("text") or ""),
        "value": str(action.get("value") or ""),
        "key": str(action.get("key") or ""),
        "key_code": int(action.get("key_code") or 0),
        "key_code_string": str(action.get("key_code_string") or ""),
        "amount": int(action.get("amount") or 0),
        "clear": bool(action.get("clear")),
        "op": str(action.get("op") or ""),
    }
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
            "wsMouse(el, " + json.dumps(_CLICK_SEQ) + ", {button: 0});\n"
            "return {ok: {element: wsDescribe(el, true), clicked: true}};\n"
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
    elif action["op"] == "press_key":
        if args["key"] == "Space":
            step = ("{op: 'char', ch: ' ', keyCode: 32, "
                    "code: 'Space'}")
        elif len(args["key"]) == 1:
            step = ("{op: 'char', ch: A.key, keyCode: A.key_code, "
                    "code: A.key_code_string}")
        else:
            step = ("{op: 'key', name: A.key, keyCode: A.key_code, "
                    "code: A.key_code_string}")
        body = (
            "if (wsIsFile(el)) wsErr('fileUpload', 'File inputs cannot be "
            "used by the built-in browser.');\n"
            "wsFocus(el);\n"
            "wsPerform(el, [" + step + "]);\n"
        )
        if args["key"] in ("PageUp", "PageDown"):
            body += (
                "window.scrollBy(0, A.key === 'PageDown'\n"
                "    ? window.innerHeight * 0.9\n"
                "    : -window.innerHeight * 0.9);\n"
            )
        body += (
            "return {ok: {element: wsDescribe(el, true), key: A.key,\n"
            "             scroll_y: window.scrollY}};\n"
        )
    elif action["op"] == "scroll":
        body = (
            "if (A.sel) { wsScroll(el); }\n"
            "else { window.scrollBy(0, A.amount || 600); }\n"
            "return {ok: {element: A.sel ? wsDescribe(el, true) : null,\n"
            "             scroll_x: window.scrollX, scroll_y: window.scrollY}};\n"
        )
    else:  # pragma: no cover - validated before this point
        raise BrowserToolError("Unknown browser action \"%s\"." % action["op"])
    return resolve + body

def run_action(window, action, prepared):
    """Run one approved page action on the visible tab."""
    target = selected_target(window)
    _assert_prepared_target(target, prepared)
    op = str(action.get("op") or "")
    if op == "open_url":
        url = _clean_url(action.get("url"))
        try:
            target.view.load_uri(url)
        except Exception as exc:
            raise BrowserToolError("Could not open that URL: %s" % exc)
        deadline = time.monotonic() + 3.0
        pump(0.25)
        while target.view.is_loading() and time.monotonic() < deadline:
            pump(0.05)
        result = {
            "element": None,
            "opened": url,
            "loading": _page_loading(target.view),
        }
    else:
        result = evaluate(
            target.view,
            _action_body(action),
            timeout=12.0,
            label="the page action")
        result = result if isinstance(result, dict) else {}
        pump(0.15)
    result["tab"] = target_state(target)
    result["page"] = page_state(target)
    return result

def selector_by(selector_type):
    return _selector_by(selector_type)

def key_info(key):
    return _key_info(key)
