# -*- coding: utf-8 -*-
"""Elements, switch-to targets and execute-script argument encoding."""

import json

from isoxya.browser.builtin.common import (
    InvalidSelectorException, NoAlertPresentException, NoSuchElementException,
    NoSuchFrameException, NoSuchWindowException, StaleElementReferenceException,
    _CLICK_SEQ, _FLAG_KEYS, _KEY_TABLE, _MOD_FLAGS,
)
from isoxya.browser.builtin.script import _wrap
from isoxya.browser.locators import SUPPORTED_BY, missing_element_message


class SwitchTo(object):
    def __init__(self, driver):
        self._driver = driver

    @property
    def alert(self):
        alert = self._driver._broker().take_alert()
        if alert is None:
            raise NoAlertPresentException("No alert is open.")
        return alert

    @property
    def active_element(self):
        """The element that currently has focus, without using a locator."""
        element = self._driver.execute_script(
            "var el = document.activeElement;\n"
            "if (!el || el === document.documentElement) el = document.body;\n"
            "return el ? wsTok(el) : null;")
        if not isinstance(element, BuiltinElement):
            raise NoSuchElementException(
                "The page has no active element to send keys to.")
        return element

    def window(self, handle):
        driver = self._driver

        def job():
            driver._sync_views_main()
            if handle not in driver._views:
                raise NoSuchWindowException("No open tab with handle %r." % (handle,))
            driver._current_handle = handle
            driver._frame_path = []
            view = driver._views[handle]
            tab_view = getattr(driver.window, "browser_tab_view", None)
            if tab_view is not None:
                page = driver._page_for(tab_view, view)
                if page is not None and tab_view.get_selected_page() is not page:
                    tab_view.set_selected_page(page)

        driver._submit(job, "switch tab")

    def frame(self, target):
        driver = self._driver
        if isinstance(target, BuiltinElement):
            step = driver._frame_index_of(target)
        elif isinstance(target, bool) or not isinstance(target, (int, str)):
            raise NoSuchFrameException("Unsupported frame target: %r" % (target,))
        elif isinstance(target, int):
            if target < 0:
                raise NoSuchFrameException("Frame index %d is out of range." % target)
            step = target
        else:
            step = str(target)
        new_path = list(driver._frame_path) + [step]

        def job():
            _handle, view = driver._resolve_current_main()
            driver._run_on(view, _wrap("wsCtx(%s); return {ok: true};" % json.dumps(new_path)),
                           None, "switch frame")

        driver._submit(job, "switch frame")
        driver._frame_path = new_path

    def parent_frame(self):
        if self._driver._frame_path:
            self._driver._frame_path.pop()

    def default_content(self):
        self._driver._frame_path = []

    def new_window(self, type_hint="tab", profile_name=None, viewport=None):
        driver = self._driver
        wanted = "window" if str(type_hint).lower() == "window" else "tab"

        def job():
            page = driver.window.create_browser_tab(
                "about:blank", select=True, profile_name=profile_name)
            driver._sync_views_main()
            handle = None
            view = None
            if page is not None:
                for candidate, candidate_view, pg in driver._order:
                    if pg is page:
                        handle = candidate
                        view = candidate_view
                        driver._current_handle = handle
                        driver._created.add(handle)
                        break
            if viewport and view is not None:
                set_fixed = getattr(view, "set_fixed_viewport", None)
                if callable(set_fixed):
                    try:
                        set_fixed(*viewport)
                    except Exception:
                        pass
            driver._frame_path = []
            return handle

        return driver._submit(job, "open new %s" % wanted)

def find_element_on(host, by, value):
    """The first matching element, or a missing-element error."""
    found = host.find_elements(by, value)
    if not found:
        raise NoSuchElementException(missing_element_message(by, value))
    return found[0]


class BuiltinElement(object):
    """A DOM node addressed through the page's element registry."""

    def __init__(self, driver, handle, token):
        self._driver = driver
        self._handle = handle
        if isinstance(token, dict):
            self._id = token.get("__e")
            self._doc = token.get("__d")
        else:
            self._id, self._doc = token

    def _token(self):
        return {"__e": self._id, "__d": self._doc}

    def _token_json(self):
        return json.dumps(self._token(), sort_keys=True)

    @property
    def id(self):
        return "%s:%s:%s" % (self._handle, self._doc, self._id)

    def __repr__(self):
        return "<BuiltinElement %s>" % self.id

    def __eq__(self, other):
        return (isinstance(other, BuiltinElement)
                and self._handle == other._handle
                and self._doc == other._doc
                and self._id == other._id)

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash((self._handle, self._doc, self._id))

    # -- bridge ----------------------------------------------------------- #
    def _run(self, body, label="element operation", timeout=None):
        return self._driver._js_on(self._handle, body, label, timeout, missing="stale")

    def _run_expr(self, expr, label="element property"):
        body = "var el = wsGet(%s);\nreturn {ok: wsEnc(%s)};" % (self._token_json(), expr)
        return self._run(body, label)

    # -- properties ------------------------------------------------------- #
    @property
    def tag_name(self):
        return str(self._run_expr("el.tagName.toLowerCase()", "tag name") or "")

    @property
    def text(self):
        return str(self._run_expr("wsText(el)", "element text") or "")

    @property
    def rect(self):
        rect = self._run_expr(
            "(function() { var r = el.getBoundingClientRect();"
            " return {x: r.left, y: r.top, width: r.width, height: r.height}; })()",
            "element rect")
        return rect if isinstance(rect, dict) else {}

    @property
    def location(self):
        rect = self.rect
        return {"x": rect.get("x", 0), "y": rect.get("y", 0)}

    @property
    def size(self):
        rect = self.rect
        return {"width": rect.get("width", 0), "height": rect.get("height", 0)}

    def get_attribute(self, name):
        return self._run_expr("wsAttrValue(el, %s)" % json.dumps(str(name)), "get attribute")

    def get_dom_attribute(self, name):
        return self._run_expr("el.getAttribute(%s)" % json.dumps(str(name)), "get attribute")

    def is_displayed(self):
        return bool(self._run_expr("wsVisible(el)", "element visibility"))

    def is_enabled(self):
        return bool(self._run_expr("wsEnabled(el)", "element state"))

    def is_selected(self):
        return bool(self._run_expr("wsSelected(el)", "element state"))

    def is_connected(self):
        try:
            return bool(self._run_expr("el.isConnected !== false", "element state"))
        except StaleElementReferenceException:
            return False

    # -- actions ----------------------------------------------------------- #
    def click(self):
        body = (
            "var el = wsGet(%s);\n"
            "var tag = (el.tagName || '').toLowerCase();\n"
            "if (tag === 'option') {\n"
            "  var sel = el.parentElement;\n"
            "  while (sel && (sel.tagName || '').toLowerCase() !== 'select') sel = sel.parentElement;\n"
            "  if (sel) {\n"
            "    if (sel.multiple) el.selected = !el.selected; else el.selected = true;\n"
            "    wsFireInput(sel, '', 'insertReplacementText', true);\n"
            "    return {ok: true};\n"
            "  }\n"
            "}\n"
            "if (!wsVisible(el)) wsErr('notInteractable', 'Element is not visible.');\n"
            "if (!wsEnabled(el)) wsErr('notInteractable', 'Element is disabled.');\n"
            "wsFocus(el);\n"
            "wsMouse(el, %s, {button: 0});\n"
            "return {ok: true};"
        ) % (self._token_json(), json.dumps(_CLICK_SEQ))
        return self._run(body, "click")

    def clear(self):
        body = (
            "var el = wsGet(%s);\n"
            "if (!wsEditable(el)) wsErr('notInteractable', 'Element is not editable.');\n"
            "var d = el.ownerDocument;\n"
            "if (el.isContentEditable) {\n"
            "  wsFocus(el);\n"
            "  try {\n"
            "    var r = d.createRange();\n"
            "    r.selectNodeContents(el);\n"
            "    var s = d.getSelection();\n"
            "    s.removeAllRanges();\n"
            "    s.addRange(r);\n"
            "    d.execCommand('delete', false);\n"
            "  } catch (e) {}\n"
            "} else {\n"
            "  wsSetValue(el, '');\n"
            "  try { el.setSelectionRange(0, 0); } catch (e) {}\n"
            "  wsFireInput(el, '', 'deleteContentBackward', true);\n"
            "}\n"
            "return {ok: true};"
        ) % self._token_json()
        return self._run(body, "clear element")

    def send_keys(self, *values):
        steps = []
        mods = {"shift": False, "ctrl": False, "alt": False, "meta": False}

        def snapshot():
            return dict(mods)

        def release(flag):
            # Modifiers are released at the end of every send_keys call so a
            # stuck Shift/Ctrl can never poison later typing.
            if not mods[flag]:
                return
            mods[flag] = False
            name, code, key_code = _FLAG_KEYS[flag]
            steps.append({"op": "mod", "name": name, "code": code,
                          "keyCode": key_code, "down": False, "mods": snapshot()})

        for value in values:
            text = value if isinstance(value, str) else str(value)
            for ch in text:
                if ch == "\ue000":  # Keys.NULL releases every modifier
                    for flag in _FLAG_KEYS:
                        release(flag)
                    continue
                info = _KEY_TABLE.get(ch)
                if info is None:
                    steps.append({"op": "char", "ch": ch, "mods": snapshot()})
                    continue
                kind, name, code, key_code = info
                if kind == "text":
                    steps.append({"op": "char", "ch": name, "code": code,
                                  "keyCode": key_code, "mods": snapshot()})
                elif kind == "modifier":
                    flag = _MOD_FLAGS[name]
                    if mods[flag]:
                        release(flag)
                    else:
                        mods[flag] = True
                        steps.append({"op": "mod", "name": name, "code": code,
                                      "keyCode": key_code, "down": True, "mods": snapshot()})
                else:
                    steps.append({"op": "key", "name": name, "code": code,
                                  "keyCode": key_code, "mods": snapshot()})
        for flag in list(_FLAG_KEYS):
            release(flag)
        if steps:
            self._driver._perform_steps(self, steps)
        return self

    def submit(self):
        body = (
            "var el = wsGet(%s);\n"
            "var form = null;\n"
            "try { form = el.form || (el.closest ? el.closest('form') : null); } catch (e) {}\n"
            "if (!form) wsErr('invalidArgument', 'Element is not inside a form.');\n"
            "try { form.requestSubmit(); } catch (e) { form.submit(); }\n"
            "return {ok: true};"
        ) % self._token_json()
        return self._run(body, "submit form")

    def find_element(self, by, value):
        return find_element_on(self, by, value)

    def find_elements(self, by, value):
        if str(by) not in SUPPORTED_BY:
            raise InvalidSelectorException(
                "Unsupported locator strategy: %s" % (by,))
        body = (
            "var el = wsGet(%s);\n"
            "var list = wsAll(el, el, %s, %s);\n"
            "return {ok: list.map(function(n) { return wsTok(n); })};"
        ) % (self._token_json(), json.dumps(str(by)), json.dumps(str(value)))
        rows = self._run(body, "find element") or []
        return [BuiltinElement(self._driver, self._handle, row) for row in rows]

def _enc_arg(value):
    """JSON-encode ``execute_script`` arguments, turning elements into tokens."""
    if isinstance(value, BuiltinElement):
        return value._token()
    if isinstance(value, (list, tuple)):
        return [_enc_arg(v) for v in value]
    if isinstance(value, dict):
        return {k: _enc_arg(v) for k, v in value.items()}
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)
