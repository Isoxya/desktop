# -*- coding: utf-8 -*-
"""Element lookup, scripting and mouse actions."""

import json
import time

from webstudio.browser.builtin.common import (
    InvalidSelectorException, NoSuchElementException, TimeoutException,
    WebDriverException, _CLICK_SEQ, _CONTEXT_SEQ, _HOVER_SEQ,
)
from webstudio.browser.builtin.element import BuiltinElement, _enc_arg
from webstudio.browser.builtin.script import _wrap
from webstudio.browser.locators import SUPPORTED_BY, missing_element_message


class BuiltinElementMixin:

    def find_element(self, by, value):
        found = self.find_elements(by, value)
        if not found:
            raise NoSuchElementException(missing_element_message(by, value))
        return found[0]

    def find_elements(self, by, value):
        if str(by) not in SUPPORTED_BY:
            raise InvalidSelectorException(
                "Unsupported locator strategy: %s" % (by,))
        body = (
            "var scope = wsCtx(%s).doc;\n"
            "var list = wsAll(scope, scope, %s, %s);\n"
            "return {ok: list.map(function(n) { return wsTok(n); })};"
        ) % (json.dumps(list(self._frame_path)), json.dumps(str(by)), json.dumps(str(value)))
        script = _wrap(body)
        state = {}

        def job():
            handle, view = self._resolve_current_main()
            state["handle"] = handle
            state["rows"] = self._run_on(view, script, None, "find element")

        self._submit(job, "find element")
        handle = state.get("handle") or self._current_handle
        return [BuiltinElement(self, handle, row) for row in (state.get("rows") or [])]

    def _as_element(self, element):
        if not isinstance(element, BuiltinElement):
            raise WebDriverException(
                "The built-in browser only accepts its own elements (got %r)." % (element,))
        if element._driver is not self:
            raise WebDriverException("The element belongs to a different browser session.")
        return element

    def _frame_index_of(self, element):
        element = self._as_element(element)
        body = (
            "var el = wsGet(%s);\n"
            "var tag = (el.tagName || '').toLowerCase();\n"
            "if (tag !== 'iframe' && tag !== 'frame') wsErr('noSuchFrame', 'Element is not a frame.');\n"
            "var frames = el.ownerDocument.querySelectorAll('iframe, frame');\n"
            "var idx = -1;\n"
            "for (var i = 0; i < frames.length; i++) if (frames[i] === el) idx = i;\n"
            "if (idx < 0) wsErr('stale', 'Frame element is no longer part of the page.');\n"
            "return {ok: idx};"
        ) % element._token_json()
        return element._run(body, "switch to frame")

    def _materialize_script_result(self, value, handle):
        """Turn returned element tokens into usable ``BuiltinElement``s."""
        if isinstance(value, dict):
            if "__e" in value and "__d" in value:
                return BuiltinElement(self, handle, value)
            return {
                key: self._materialize_script_result(child, handle)
                for key, child in value.items()
            }
        if isinstance(value, list):
            return [self._materialize_script_result(child, handle)
                    for child in value]
        return value

    def execute_script(self, script, *args):
        body = (
            "var A = %s;\n"
            "var __f = wsCtx(%s);\n"
            # Shadow document/window/location inside the user function only:
            # hoisting them at wrapper scope would break the helpers above
            # (they must see the real window).
            "var __user = function() {\n"
            "var document = __f.doc, window = __f.win, location = __f.win.location;\n"
            "%s\n"
            "};\n"
            "var __res = __user.apply(null, wsDec(A));\n"
            "return {ok: wsEnc(__res)};"
        ) % (json.dumps(_enc_arg(list(args))), json.dumps(list(self._frame_path)), script)
        result = self._js(body, "execute script")
        return self._materialize_script_result(result, self._current_handle)

    def execute_async_script(self, script, *args, timeout=None):
        if timeout is None:
            timeout = getattr(self, "_script_timeout", None)
        result = self._js_async(
            script, "execute async script", timeout=timeout,
            args_json=json.dumps(_enc_arg(list(args))),
            frame_path=list(self._frame_path))
        return self._materialize_script_result(result, self._current_handle)

    def _network_idle_state(self, timeout=None):
        body = (
            "var f = wsCtx(%s);\n"
            "var s = f.win.__wsNetworkIdle || {pending: 0, events: 0};\n"
            "return {ok: {pending: Number(s.pending || 0),\n"
            "             events: Number(s.events || 0),\n"
            "             ready: String(f.doc.readyState || '')}};"
        ) % json.dumps(list(self._frame_path))
        script = _wrap(body)
        state = {}

        def job():
            _handle, view = self._resolve_current_main()
            state["state"] = self._run_on(
                view, script, timeout, "network idle")
            state["loading"] = bool(view.is_loading())

        self._submit(job, "network idle", timeout)
        value = dict(state.get("state") or {})
        value["loading"] = bool(state.get("loading", False))
        return value

    def wait_for_network_idle(self, timeout=10, idle_time=0.5):
        """Wait until page fetch/XHR work and WebKit loading have settled."""
        timeout = max(0.0, float(timeout))
        idle_time = max(0.0, float(idle_time))
        deadline = time.monotonic() + timeout
        idle_since = None
        last_activity = None
        while True:
            if getattr(self.window, "stop_requested", False):
                raise TimeoutException("Stopped by user while waiting for network idle")
            remaining = max(0.05, deadline - time.monotonic())
            state = self._network_idle_state(remaining)
            now = time.monotonic()
            ready = (state.get("ready") == "complete"
                     and not state.get("loading", False))
            pending = int(state.get("pending") or 0)
            activity = state.get("events")
            if ready and pending == 0:
                # The event counter changes even for fetch/XHR calls that
                # begin and end between two polls, so a short request cannot
                # be missed just because its pending count was sampled before
                # and after it.
                if idle_since is None or activity != last_activity:
                    idle_since = now
                    last_activity = activity
                elif now - idle_since >= idle_time:
                    return True
            else:
                idle_since = None
                last_activity = None
            if now >= deadline:
                raise TimeoutException(
                    "Network did not become idle within %.1fs" % timeout)
            self.pump_main(min(0.05, max(0.0, deadline - now)))

    def _perform_steps(self, element, steps, label="type text"):
        element = self._as_element(element)
        body = (
            "var el = wsGet(%s);\n"
            "if (wsIsFile(el))\n"
            "  wsErr('fileUpload', 'File inputs cannot be filled by the built-in browser yet.');\n"
            "if (!wsVisible(el)) wsErr('notInteractable', 'Element is not visible.');\n"
            "wsFocus(el);\n"
            "wsPerform(el, %s);\n"
            "return {ok: true};"
        ) % (element._token_json(), json.dumps(steps))
        return self._js_on(element._handle, body, label, missing="stale")

    def _mouse_body(self, element, extra, label):
        element = self._as_element(element)
        body = (
            "var el = wsGet(%s);\n"
            "if (!wsVisible(el)) wsErr('notInteractable', 'Element is not visible.');\n"
            "if (!wsEnabled(el)) wsErr('notInteractable', 'Element is disabled.');\n"
            "wsFocus(el);\n"
            "%s\n"
            "return {ok: true};"
        ) % (element._token_json(), extra)
        return self._js_on(element._handle, body, label, missing="stale")

    def move_to(self, element):
        return self._mouse_body(
            element, "wsMouse(el, %s, {button: 0});" % json.dumps(_HOVER_SEQ), "hover")

    def double_click(self, element):
        return self._mouse_body(
            element,
            "wsMouse(el, %s, {button: 0, detail: 1});\n"
            "wsMouse(el, ['pointerdown','mousedown','pointerup','mouseup','click'], {button: 0, detail: 2});\n"
            "wsMouse(el, ['dblclick'], {button: 0, detail: 2});" % json.dumps(_CLICK_SEQ),
            "double click")

    def context_click(self, element):
        return self._mouse_body(
            element, "wsMouse(el, %s, {button: 2});" % json.dumps(_CONTEXT_SEQ), "right click")

    def drag_and_drop(self, source, target):
        source = self._as_element(source)
        target = self._as_element(target)
        body = (
            "var s = wsGet(%s), t = wsGet(%s);\n"
            "if (!wsVisible(s)) wsErr('notInteractable', 'Drag source is not visible.');\n"
            "if (!wsVisible(t)) wsErr('notInteractable', 'Drop target is not visible.');\n"
            "wsFocus(s);\n"
            "wsMouse(s, %s, {button: 0});\n"
            "wsMouse(s, ['pointerdown', 'mousedown'], {button: 0});\n"
            "var ps = wsPoint(s), pt = wsPoint(t);\n"
            "var dt = null;\n"
            "try { dt = new DataTransfer(); } catch (e) {}\n"
            "function step(node, frac) {\n"
            "  var at = {x: ps.x + (pt.x - ps.x) * frac, y: ps.y + (pt.y - ps.y) * frac};\n"
            "  wsMouse(node, ['pointermove', 'mousemove'], {button: 0, hold: true, at: at});\n"
            "}\n"
            "step(s, 0.4);\n"
            "step(s, 0.75);\n"
            "step(t, 1.0);\n"
            "function drag(node, type) {\n"
            "  if (!dt) return;\n"
            "  var view = node.ownerDocument.defaultView;\n"
            "  var init = {bubbles: true, cancelable: true, view: view,\n"
            "              clientX: pt.x, clientY: pt.y, screenX: pt.x, screenY: pt.y,\n"
            "              dataTransfer: dt};\n"
            "  try { node.dispatchEvent(new DragEvent(type, init)); }\n"
            "  catch (e) { try { node.dispatchEvent(new MouseEvent(type, init)); } catch (e2) {} }\n"
            "}\n"
            "drag(s, 'dragstart');\n"
            "drag(t, 'dragenter');\n"
            "drag(t, 'dragover');\n"
            "drag(t, 'drop');\n"
            "drag(s, 'dragend');\n"
            "wsMouse(t, ['pointerup', 'mouseup'], {button: 0});\n"
            "return {ok: true};"
        ) % (source._token_json(), target._token_json(), json.dumps(_HOVER_SEQ))
        return self._js_on(source._handle, body, "drag and drop", missing="stale")
