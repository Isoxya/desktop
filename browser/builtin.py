# -*- coding: utf-8 -*-
"""WebDriver implementation that drives the embedded WebKitGTK browser.

Choosing "Built-in Browser" in the settings makes automations run directly on
the browser panel that ships with WebStudio instead of launching an external
browser through Selenium.

The executor runs on a worker thread while GTK/WebKit may only be used from
the main thread, so every operation is submitted to the GTK main loop with
``GLib.idle_add`` and the worker thread waits on an event.  JavaScript results
come back through ``evaluate_javascript_finish`` and are converted to plain
Python data with ``JSC.Value.to_json``.
"""
import json
import threading
import time
import weakref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

try:
    gi.require_version("WebKit", "6.0")
    HAS_WEBKIT = True
except (ValueError, ImportError):
    HAS_WEBKIT = False

from gi.repository import GLib

if HAS_WEBKIT:
    from gi.repository import WebKit
else:  # pragma: no cover - keeps the module importable without WebKit
    WebKit = None

# Use the real Selenium exception classes when they exist so the executor's
# ``except`` clauses match whatever the driver raises; otherwise fall back to
# the bundled stand-ins.
try:
    from selenium.common.exceptions import (
        TimeoutException,
        NoSuchElementException,
        StaleElementReferenceException,
        NoAlertPresentException,
        NoSuchFrameException,
        NoSuchWindowException,
        ElementNotInteractableException,
        InvalidSelectorException,
        WebDriverException,
    )
except ImportError:
    from webstudio.browser.selenium_shims import (
        TimeoutException,
        NoSuchElementException,
        StaleElementReferenceException,
        NoAlertPresentException,
        NoSuchFrameException,
        NoSuchWindowException,
        ElementNotInteractableException,
        InvalidSelectorException,
        WebDriverException,
    )

BROWSER_LABEL = "Built-in Browser"
BROWSER_NAME = "Builtin"
BROWSER_TYPE = "builtin"

JOB_TIMEOUT = 30.0        # one bridge round trip (JS, snapshot, cookies, ...)
NAV_TIMEOUT = 30.0        # waiting for a page load to finish
DIALOG_GRACE_MS = 700     # how often an unanswered dialog gets re-checked
DIALOG_MAX_HOLD_MS = 6000 # never hold an unhandled dialog longer than this
ALERT_TTL_S = 5.0         # keep answered dialogs visible to late Accept/Dismiss actions


def is_builtin_config(config):
    """True when the webdriver config selects the embedded browser."""
    if not isinstance(config, dict):
        return False
    if str(config.get("browser_type", "")).strip().lower() == BROWSER_TYPE:
        return True
    return str(config.get("browser", "")).strip().lower() == BROWSER_NAME.lower()


# --------------------------------------------------------------------------- #
# JavaScript helpers (prepended to every script we run in the page)
# --------------------------------------------------------------------------- #
_JS_HELPERS = r"""
var W = window;
if (!W.__ws || typeof W.__wsd !== "string") {
    W.__ws = new Map();
    W.__wsn = 0;
    W.__wsd = Math.random().toString(36).slice(2, 11) + "-" + Date.now().toString(36);
}
var WS = W.__ws, WD = W.__wsd;

function wsErr(code, msg) {
    var e = new Error(msg || code);
    e.__code = code;
    throw e;
}
function wsTok(node) {
    var found = null;
    WS.forEach(function(n, k) { if (found === null && n === node) found = k; });
    if (found === null) { found = ++W.__wsn; WS.set(found, node); }
    return {__e: found, __d: WD};
}
function wsGet(t) {
    if (!t || typeof t !== "object" || typeof t.__e !== "number")
        wsErr("invalidArgument", "Not a valid element reference");
    if (typeof t.__d !== "string" || W.__wsd !== t.__d || !W.__ws)
        wsErr("stale", "Element belongs to a page state that no longer exists");
    var n = W.__ws.get(t.__e);
    if (!n) wsErr("stale", "Element reference is no longer valid");
    if (n.isConnected === false) wsErr("stale", "Element is no longer attached to the page");
    return n;
}
function wsEnc(v, depth) {
    if (v === null || v === undefined) return null;
    var t = typeof v;
    if (t === "number") return isFinite(v) ? v : String(v);
    if (t === "string" || t === "boolean") return v;
    if (t === "function") return String(v);
    if (v instanceof Node) return wsTok(v);
    if (v instanceof Date) return v.toISOString();
    depth = depth || 0;
    if (depth > 12) return String(v);
    if (Array.isArray(v)) return v.map(function(x) { return wsEnc(x, depth + 1); });
    if (v instanceof Map) { var m = {}; v.forEach(function(x, k) { m[String(k)] = wsEnc(x, depth + 1); }); return m; }
    if (v instanceof Set) return Array.from(v).map(function(x) { return wsEnc(x, depth + 1); });
    if (t === "object") {
        var out = {};
        for (var k in v) {
            if (!Object.prototype.hasOwnProperty.call(v, k)) continue;
            try { out[k] = wsEnc(v[k], depth + 1); } catch (e) { out[k] = String(v[k]); }
        }
        return out;
    }
    return String(v);
}
function wsDec(v, depth) {
    if (v === null || typeof v !== "object") return v;
    if (typeof v.__e === "number" && typeof v.__d === "string") return wsGet(v);
    depth = depth || 0;
    if (depth > 12) return v;
    if (Array.isArray(v)) return v.map(function(x) { return wsDec(x, depth + 1); });
    var out = {};
    for (var k in v) if (Object.prototype.hasOwnProperty.call(v, k)) out[k] = wsDec(v[k], depth + 1);
    return out;
}
function wsCtx(path) {
    var doc = document, win = W;
    path = path || [];
    for (var i = 0; i < path.length; i++) {
        var step = path[i];
        var frames = doc.querySelectorAll("iframe, frame");
        var target = null;
        if (typeof step === "number") {
            target = frames[step] || null;
        } else {
            for (var j = 0; j < frames.length; j++) {
                if (frames[j].name === step || frames[j].id === step) { target = frames[j]; break; }
            }
        }
        if (!target) wsErr("noSuchFrame", "No frame matches " + JSON.stringify(step));
        try { win = target.contentWindow; doc = win.document; }
        catch (e) { wsErr("noSuchFrame", "Frame " + JSON.stringify(step) + " cannot be automated (cross-origin)"); }
        if (!doc) wsErr("noSuchFrame", "Frame document is not available");
    }
    return {win: win, doc: doc};
}
function wsQuoted(v) { return '"' + String(v).replace(/\\/g, "\\\\").replace(/"/g, '\\"') + '"'; }
function wsNorm(s) { return String(s).replace(/\s+/g, " ").replace(/^\s|\s$/g, ""); }
function wsAll(scope, ctxNode, by, value) {
    var res = [];
    value = String(value);
    if (by === "css selector") {
        try { res = Array.prototype.slice.call(scope.querySelectorAll(value)); }
        catch (e) { wsErr("invalidSelector", "Invalid CSS selector '" + value + "': " + e.message); }
    } else if (by === "id") {
        if (scope.getElementById) { var byId = scope.getElementById(value); if (byId) res = [byId]; }
        else res = Array.prototype.slice.call(scope.querySelectorAll("#" + (window.CSS && CSS.escape ? CSS.escape(value) : value)));
    } else if (by === "name") {
        res = Array.prototype.slice.call(scope.querySelectorAll("[name=" + wsQuoted(value) + "]"));
    } else if (by === "tag name") {
        res = Array.prototype.slice.call(scope.getElementsByTagName(value));
    } else if (by === "class name") {
        res = Array.prototype.slice.call(scope.getElementsByClassName(value));
    } else if (by === "xpath") {
        var r;
        try { r = (scope.ownerDocument || scope).evaluate(value, ctxNode || scope, null, XPathResult.ORDERED_NODE_SNAPSHOT_TYPE, null); }
        catch (e) { wsErr("invalidSelector", "Invalid XPath '" + value + "': " + e.message); }
        for (var i = 0; i < r.snapshotLength; i++) { var n = r.snapshotItem(i); if (n && n.nodeType === 1) res.push(n); }
    } else if (by === "link text" || by === "partial link text") {
        var anchors = scope.getElementsByTagName("a");
        var want = wsNorm(value);
        for (var a = 0; a < anchors.length; a++) {
            var txt = wsNorm(anchors[a].textContent || "");
            if (by === "link text" ? txt === want : txt.indexOf(want) >= 0) res.push(anchors[a]);
        }
    } else {
        wsErr("invalidSelector", "Unsupported locator strategy: " + by);
    }
    return res;
}
function wsVisible(node) {
    if (!node || node.nodeType !== 1 || node.isConnected === false) return false;
    var d = node.ownerDocument, view = d && d.defaultView;
    if (!view) return false;
    var st;
    try { st = view.getComputedStyle(node); } catch (e) { return false; }
    if (st.display === "none" || st.visibility === "hidden" || st.visibility === "collapse") return false;
    var r = node.getBoundingClientRect();
    return !(r.width === 0 && r.height === 0);
}
function wsEnabled(node) {
    if (!node) return false;
    if (node.disabled === true) return false;
    try { if (node.closest && node.closest("fieldset[disabled]")) return false; } catch (e) {}
    return true;
}
function wsSelected(node) {
    if (!node) return false;
    var tag = (node.tagName || "").toLowerCase();
    if (tag === "input") return node.type === "checkbox" || node.type === "radio" ? !!node.checked : false;
    if (tag === "option") return !!node.selected;
    if (node.getAttribute && node.getAttribute("aria-selected")) return node.getAttribute("aria-selected") === "true";
    return false;
}
function wsText(node) {
    if (!node) return "";
    var tag = (node.tagName || "").toLowerCase();
    if (tag === "option") return wsNorm(node.textContent || "");
    var t = node.innerText;
    return typeof t === "string" ? t : (node.textContent || "");
}
function wsAttrValue(el, name) {
    name = String(name);
    if (!el.getAttribute) return null;
    if (name === "href" || name === "src" || name === "action") {
        var raw = el.getAttribute(name);
        if (raw === null) return null;
        try { return new URL(raw, el.ownerDocument.baseURI).href; } catch (e) { return raw; }
    }
    var prop = null;
    try { prop = el[name]; } catch (e) { prop = null; }
    if (prop !== null && prop !== undefined) {
        var t = typeof prop;
        if (t === "boolean") return prop ? "true" : null;
        if (t === "string" || t === "number") return String(prop);
    }
    return el.getAttribute(name);
}
function wsFocus(node) {
    var d = node.ownerDocument;
    var active = d.activeElement;
    if (active && active !== node && typeof active.blur === "function") { try { active.blur(); } catch (e) {} }
    if (typeof node.focus === "function") {
        try { node.focus({preventScroll: true}); } catch (e) { try { node.focus(); } catch (e2) {} }
    }
}
function wsScroll(node) {
    try { node.scrollIntoView({block: "center", inline: "center", behavior: "instant"}); }
    catch (e) { try { node.scrollIntoView({block: "center", inline: "center"}); } catch (e2) {} }
}
function wsPoint(node) {
    var view = node.ownerDocument.defaultView;
    var r = node.getBoundingClientRect();
    var x = r.left + r.width / 2, y = r.top + r.height / 2;
    var maxX = Math.max(0, (view && view.innerWidth) ? view.innerWidth - 1 : x);
    var maxY = Math.max(0, (view && view.innerHeight) ? view.innerHeight - 1 : y);
    return {x: Math.min(Math.max(x, 0), maxX), y: Math.min(Math.max(y, 0), maxY)};
}
function wsButtonMask(button) { return button === 1 ? 4 : (button === 2 ? 2 : 1); }
function wsMouse(node, seq, opts) {
    opts = opts || {};
    var d = node.ownerDocument, view = d.defaultView;
    wsScroll(node);
    var p = opts.at || wsPoint(node);
    var button = opts.button || 0;
    var mask = opts.buttons !== undefined ? opts.buttons : wsButtonMask(button);
    for (var i = 0; i < seq.length; i++) {
        var type = seq[i];
        var isDown = /down$/.test(type);
        var isUp = /up$|click$|contextmenu$/.test(type);
        var buttons = isDown ? mask : ((opts.hold && !isUp) ? mask : 0);
        var b = (isDown || isUp) ? button : 0;
        var init = {
            bubbles: true, cancelable: true, composed: true, view: view,
            clientX: p.x, clientY: p.y, screenX: p.x, screenY: p.y,
            button: b, buttons: buttons,
            detail: opts.detail === undefined ? 1 : opts.detail,
            shiftKey: !!(opts.mods && opts.mods.shift), ctrlKey: !!(opts.mods && opts.mods.ctrl),
            altKey: !!(opts.mods && opts.mods.alt), metaKey: !!(opts.mods && opts.mods.meta)
        };
        var ev;
        if (type.indexOf("pointer") === 0) {
            init.pointerId = 1; init.pointerType = "mouse"; init.isPrimary = true;
            init.width = 1; init.height = 1; init.pressure = (isDown || opts.hold) ? 0.5 : 0;
            init.tiltX = 0; init.tiltY = 0;
            try { ev = new PointerEvent(type, init); } catch (e) { continue; }
        } else {
            ev = new MouseEvent(type, init);
        }
        node.dispatchEvent(ev);
    }
    return p;
}
function wsKeyEvent(node, type, key, keyCode, code, mods, charCode) {
    var view = node.ownerDocument.defaultView;
    var init = {
        key: key, code: code || "", keyCode: keyCode, which: keyCode,
        charCode: charCode === undefined ? 0 : charCode,
        bubbles: true, cancelable: true, composed: true, view: view,
        shiftKey: !!mods.shift, ctrlKey: !!mods.ctrl, altKey: !!mods.alt, metaKey: !!mods.meta
    };
    var ev;
    try { ev = new KeyboardEvent(type, init); } catch (e) { return true; }
    try {
        if (keyCode && ev.keyCode !== keyCode) Object.defineProperty(ev, "keyCode", {value: keyCode, configurable: true});
        if (keyCode && ev.which !== keyCode) Object.defineProperty(ev, "which", {value: keyCode, configurable: true});
        if (charCode && ev.charCode !== charCode) Object.defineProperty(ev, "charCode", {value: charCode, configurable: true});
    } catch (e) {}
    return node.dispatchEvent(ev);
}
function wsSetValue(el, value) {
    var proto = Object.getPrototypeOf(el), desc = null;
    while (proto) {
        desc = Object.getOwnPropertyDescriptor(proto, "value");
        if (desc && desc.set) break;
        proto = Object.getPrototypeOf(proto);
    }
    if (desc && desc.set) desc.set.call(el, String(value));
    else el.value = String(value);
    return true;
}
function wsFireInput(el, data, inputType, alsoChange) {
    var ev;
    try { ev = new InputEvent("input", {bubbles: true, composed: true, data: data || "", inputType: inputType || "insertText"}); }
    catch (e) { ev = new Event("input", {bubbles: true}); }
    el.dispatchEvent(ev);
    if (alsoChange) el.dispatchEvent(new Event("change", {bubbles: true}));
}
function wsIsFile(el) {
    return (el.tagName || "").toLowerCase() === "input" && String(el.type).toLowerCase() === "file";
}
function wsEditable(el) {
    var tag = (el.tagName || "").toLowerCase();
    if (el.isContentEditable) return true;
    if (tag === "textarea") return true;
    if (tag === "input") {
        return ["text", "search", "url", "tel", "email", "password", "number", "date", "time",
                "datetime-local", "month", "week", ""].indexOf(String(el.type || "text").toLowerCase()) >= 0;
    }
    return false;
}
function wsInsertText(el, text) {
    if (wsIsFile(el)) return false;
    var d = el.ownerDocument;
    if (el.isContentEditable) {
        var ok = false;
        try { ok = d.execCommand("insertText", false, text); } catch (e) { ok = false; }
        if (!ok) {
            try { el.focus(); ok = d.execCommand("insertText", false, text); } catch (e2) { ok = false; }
        }
        return ok;
    }
    var tag = (el.tagName || "").toLowerCase();
    if (tag !== "input" && tag !== "textarea") return false;
    var cur = String(el.value === null || el.value === undefined ? "" : el.value);
    var s = typeof el.selectionStart === "number" ? el.selectionStart : cur.length;
    var e = typeof el.selectionEnd === "number" ? el.selectionEnd : s;
    var nv = cur.slice(0, s) + text + cur.slice(e);
    wsSetValue(el, nv);
    try { el.setSelectionRange(s + text.length, s + text.length); } catch (err) {}
    wsFireInput(el, text, "insertText", false);
    return true;
}
function wsDeleteText(el, forward) {
    var d = el.ownerDocument;
    if (el.isContentEditable) {
        try { d.execCommand(forward ? "forwardDelete" : "delete", false); return true; } catch (e) { return false; }
    }
    var tag = (el.tagName || "").toLowerCase();
    if (tag !== "input" && tag !== "textarea") return false;
    if (typeof el.selectionStart !== "number") return false;
    var cur = String(el.value === null || el.value === undefined ? "" : el.value);
    var s = el.selectionStart, e = el.selectionEnd, ns, ne;
    if (s !== e) { ns = s; ne = e; }
    else if (forward) { if (s >= cur.length) return false; ns = s; ne = s + 1; }
    else { if (s <= 0) return false; ns = s - 1; ne = s; }
    wsSetValue(el, cur.slice(0, ns) + cur.slice(ne));
    try { el.setSelectionRange(ns, ns); } catch (err) {}
    wsFireInput(el, "", forward ? "deleteContentForward" : "deleteContentBackward", false);
    return true;
}
function wsCaretMove(el, which) {
    var tag = (el.tagName || "").toLowerCase();
    if (tag !== "input" && tag !== "textarea") return false;
    if (typeof el.selectionStart !== "number") return false;
    var cur = String(el.value === null || el.value === undefined ? "" : el.value);
    var s = el.selectionStart, e = el.selectionEnd, ns, ne;
    if (which === "left") { if (s === e) { ns = Math.max(0, s - 1); ne = ns; } else { ns = ne = s; } }
    else if (which === "right") { if (s === e) { ns = ne = Math.min(cur.length, s + 1); } else { ns = ne = e; } }
    else if (which === "home") { ns = ne = 0; }
    else { ns = ne = cur.length; }
    try { el.setSelectionRange(ns, ne); } catch (err) { return false; }
    return true;
}
function wsTabMove(el, shift) {
    var d = el.ownerDocument;
    var sel = d.querySelectorAll("a[href], button, input, select, textarea, [tabindex]");
    var list = [];
    for (var i = 0; i < sel.length; i++) {
        var n = sel[i];
        var ti = n.getAttribute ? n.getAttribute("tabindex") : null;
        if (ti !== null && ti !== "") {
            var pv = parseInt(ti, 10);
            if (isNaN(pv) || pv < 0) continue;
        }
        if (!wsVisible(n) || !wsEnabled(n)) continue;
        list.push(n);
    }
    if (!list.length) return;
    var cur = -1;
    for (var j = 0; j < list.length; j++) if (list[j] === el || list[j] === d.activeElement) cur = j;
    var next = cur < 0 ? (shift ? list.length - 1 : 0)
                       : (shift ? (cur - 1 + list.length) % list.length : (cur + 1) % list.length);
    var target = list[next];
    try { target.focus({preventScroll: false}); } catch (e) { try { target.focus(); } catch (e2) {} }
}
function wsEnter(el) {
    var tag = (el.tagName || "").toLowerCase();
    if (el.isContentEditable) { wsInsertText(el, "\n"); return; }
    if (tag === "textarea") { wsInsertText(el, "\n"); return; }
    var form = null;
    try { form = el.form || (el.closest ? el.closest("form") : null); } catch (e) { form = null; }
    if (form && tag === "input") {
        try { form.requestSubmit(); return; } catch (e) {}
        try { form.submit(); return; } catch (e2) {}
    }
}
function wsPerform(el, steps) {
    var d = el.ownerDocument;
    for (var i = 0; i < steps.length; i++) {
        var st = steps[i];
        var mods = st.mods || {};
        var key = st.name || "";
        var kc = st.keyCode || 0;
        var code = st.code || "";
        if (st.op === "mod") {
            wsKeyEvent(el, st.down ? "keydown" : "keyup", key, kc, code, mods, 0);
            continue;
        }
        if (st.op === "char") {
            var ch = st.ch;
            if (mods.shift && /[a-z]/.test(ch)) ch = ch.toUpperCase();
            var useKc = st.keyCode || ch.toUpperCase().charCodeAt(0);
            var useCode = st.code || (/^[a-z]$/i.test(ch) ? "Key" + ch.toUpperCase()
                            : (/^[0-9]$/.test(ch) ? "Digit" + ch : (ch === " " ? "Space" : "")));
            if (ch === " ") useKc = 32;
            if (!wsKeyEvent(el, "keydown", ch, useKc, useCode, mods, 0)) continue;
            var pc = ch.length === 1 ? ch.charCodeAt(0) : 0;
            var pressOk = wsKeyEvent(el, "keypress", ch, pc || useKc, useCode, mods, pc);
            if (pressOk && wsEditable(el)) wsInsertText(el, ch);
            wsKeyEvent(el, "keyup", ch, useKc, useCode, mods, 0);
            continue;
        }
        if (st.op === "key") {
            if (key === "Escape") {
                wsKeyEvent(el, "keydown", key, kc, code, mods, 0);
                wsKeyEvent(el, "keyup", key, kc, code, mods, 0);
                continue;
            }
            if (key === "Tab") {
                var nc = wsKeyEvent(el, "keydown", key, kc, code, mods, 0);
                if (nc) wsTabMove(el, !!mods.shift);
                wsKeyEvent(el, "keyup", key, kc, code, mods, 0);
                continue;
            }
            if (key === "Backspace" || key === "Delete") {
                if (!wsKeyEvent(el, "keydown", key, kc, code, mods, 0)) continue;
                if (wsEditable(el)) wsDeleteText(el, key === "Delete");
                wsKeyEvent(el, "keyup", key, kc, code, mods, 0);
                continue;
            }
            if (key === "ArrowLeft" || key === "ArrowRight" || key === "Home" || key === "End") {
                if (!wsKeyEvent(el, "keydown", key, kc, code, mods, 0)) continue;
                wsCaretMove(el, key === "ArrowLeft" ? "left" : (key === "ArrowRight" ? "right"
                            : (key === "Home" ? "home" : "end")));
                wsKeyEvent(el, "keyup", key, kc, code, mods, 0);
                continue;
            }
            if (key === "Enter") {
                var downOk = wsKeyEvent(el, "keydown", key, kc, code, mods, 0);
                var pressOk2 = wsKeyEvent(el, "keypress", key, kc, code, mods, 13);
                if (downOk && pressOk2) wsEnter(el);
                wsKeyEvent(el, "keyup", key, kc, code, mods, 0);
                continue;
            }
            wsKeyEvent(el, "keydown", key, kc, code, mods, 0);
            wsKeyEvent(el, "keyup", key, kc, code, mods, 0);
            continue;
        }
    }
}
function wsParseCookies() {
    var out = [];
    var raw = "";
    try { raw = document.cookie || ""; } catch (e) { raw = ""; }
    if (!raw) return out;
    var host = "";
    try { host = location.hostname; } catch (e) { host = ""; }
    var parts = raw.split("; ");
    for (var i = 0; i < parts.length; i++) {
        var idx = parts[i].indexOf("=");
        if (idx < 0) continue;
        out.push({name: parts[i].slice(0, idx), value: parts[i].slice(idx + 1), domain: host, path: "/"});
    }
    return out;
}
"""

_JS_WRAP = (
    "(function() {\n"
    "%s\n"
    "try {\n"
    "%s\n"
    "} catch (e) {\n"
    "  return {e: {code: (e && e.__code) ? e.__code : \"javascriptError\",\n"
    "              msg: String((e && e.message !== undefined && e.message !== null) ? e.message : e)}};\n"
    "}\n"
    "})()"
)

_JS_EXCEPTIONS = {
    "noSuchElement": NoSuchElementException,
    "stale": StaleElementReferenceException,
    "noSuchFrame": NoSuchFrameException,
    "invalidSelector": InvalidSelectorException,
    "notInteractable": ElementNotInteractableException,
    "noAlert": NoAlertPresentException,
    "noSuchWindow": NoSuchWindowException,
    "fileUpload": WebDriverException,
    "invalidArgument": WebDriverException,
    "javascriptError": WebDriverException,
}


def _wrap(body):
    """Wrap a JS statement body so page errors come back as protocol data."""
    return _JS_WRAP % (_JS_HELPERS, body)


def _decode(result):
    """Turn a ``{ok: ...}`` / ``{e: ...}`` payload into a value or an exception."""
    if isinstance(result, dict) and isinstance(result.get("e"), dict):
        err = result["e"]
        code = str(err.get("code") or "javascriptError")
        cls = _JS_EXCEPTIONS.get(code, WebDriverException)
        raise cls(str(err.get("msg") or code))
    if isinstance(result, dict) and "ok" in result:
        return result["ok"]
    return result


def javascript_to_python(value):
    """Convert a finished ``JSC.Value`` into plain Python data."""
    if value is None:
        return None
    to_json = getattr(value, "to_json", None)
    if callable(to_json):
        raw = to_json(0)
        if raw is None:
            return None
        if isinstance(raw, (dict, list)):
            return raw
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return raw
    to_string = getattr(value, "to_string", None)
    if callable(to_string):
        try:
            return json.loads(to_string())
        except Exception:
            try:
                return to_string()
            except Exception:
                return str(value)
    return str(value)


# --------------------------------------------------------------------------- #
# WebDriver key codes (Unicode private use area, U+E000..U+E040)
# --------------------------------------------------------------------------- #
# kind: "modifier" -> held while typing, "text" -> insertable character,
# "special" -> a named key press.
_KEY_TABLE = {
    "\ue001": ("special", "Cancel", "", 3),
    "\ue002": ("special", "Backspace", "Backspace", 8),
    "\ue003": ("special", "Tab", "Tab", 9),
    "\ue004": ("special", "Clear", "Clear", 12),
    "\ue005": ("special", "Enter", "Enter", 13),
    "\ue006": ("special", "Enter", "Enter", 13),
    "\ue007": ("modifier", "Shift", "ShiftLeft", 16),
    "\ue008": ("modifier", "Control", "ControlLeft", 17),
    "\ue009": ("modifier", "Alt", "AltLeft", 18),
    "\ue00a": ("special", "Pause", "Pause", 19),
    "\ue00b": ("special", "Escape", "Escape", 27),
    "\ue00c": ("text", " ", "Space", 32),
    "\ue00d": ("special", "PageUp", "PageUp", 33),
    "\ue00e": ("special", "PageDown", "PageDown", 34),
    "\ue00f": ("special", "End", "End", 35),
    "\ue010": ("special", "Home", "Home", 36),
    "\ue011": ("special", "ArrowLeft", "ArrowLeft", 37),
    "\ue012": ("special", "ArrowUp", "ArrowUp", 38),
    "\ue013": ("special", "ArrowRight", "ArrowRight", 39),
    "\ue014": ("special", "ArrowDown", "ArrowDown", 40),
    "\ue015": ("special", "Insert", "Insert", 45),
    "\ue016": ("special", "Delete", "Delete", 46),
    "\ue017": ("special", ";", "Semicolon", 186),
    "\ue018": ("special", "=", "Equal", 187),
    "\ue02a": ("special", "*", "NumpadMultiply", 106),
    "\ue02b": ("special", "+", "NumpadAdd", 107),
    "\ue02c": ("special", "Separator", "NumpadSeparator", 108),
    "\ue02d": ("special", "-", "NumpadSubtract", 109),
    "\ue02e": ("special", ".", "NumpadDecimal", 110),
    "\ue02f": ("special", "/", "NumpadDivide", 111),
    "\ue03d": ("modifier", "Meta", "MetaLeft", 91),
    "\ue040": ("special", "ZenkakuHankaku", "", 243),
}
for _n in range(10):  # NUMPAD0..NUMPAD9
    _KEY_TABLE[chr(0xe019 + _n)] = ("special", str(_n), "Numpad%d" % _n, 96 + _n)
for _n in range(12):  # F1..F12
    _KEY_TABLE[chr(0xe031 + _n)] = ("special", "F%d" % (_n + 1), "F%d" % (_n + 1), 112 + _n)

_MOD_FLAGS = {"Shift": "shift", "Control": "ctrl", "Alt": "alt", "Meta": "meta"}
_MOD_PUA = {"shift": "\ue007", "ctrl": "\ue008", "alt": "\ue009", "meta": "\ue03d"}


# --------------------------------------------------------------------------- #
# JavaScript dialog (alert / confirm / prompt) handling
# --------------------------------------------------------------------------- #
class _DialogRecord(object):
    __slots__ = ("view", "dtype", "message", "default_text", "dialog",
                 "answered", "typed_text", "created", "expires")

    def __init__(self, view, dtype, message, default_text, dialog):
        self.view = view
        self.dtype = dtype
        self.message = message
        self.default_text = default_text
        self.dialog = dialog
        self.answered = False
        self.typed_text = None
        self.created = time.monotonic()
        self.expires = None


class DialogBroker(object):
    """Keeps page dialogs open so automations can read and answer them.

    While an automation runs, ``script-dialog`` is held (the page blocks until
    we resolve it) so ``switch_to.alert`` can see it.  Unanswered dialogs are
    auto-accepted after a short grace period so a page can never stay stuck;
    answered ones stay visible briefly so a later "Accept Alert" action still
    behaves like it would in a real browser.
    """

    def __init__(self, window):
        self.window = window
        self.pending = []
        self.recent = []
        self._hooked = weakref.WeakSet()

    def _log(self, msg):
        try:
            log = getattr(self.window, "log_message", None)
            if callable(log):
                log(msg)
            else:
                print(msg)
        except Exception:
            pass

    # -- wiring ----------------------------------------------------------- #
    def hook(self, view):
        if view in self._hooked:
            return
        try:
            view.connect("script-dialog", self._on_script_dialog)
        except Exception:
            return
        try:
            self._hooked.add(view)
        except TypeError:
            pass

    def _on_script_dialog(self, view, dialog):
        # Outside a run the page gets WebKit's own dialog (normal browsing).
        if not getattr(self.window, "is_running", False):
            return False
        try:
            dtype = dialog.get_dialog_type()
            if dtype == WebKit.ScriptDialogType.BEFORE_UNLOAD_CONFIRM:
                # Never block navigation: always proceed during an automation.
                dialog.confirm_set_confirmed(True)
                dialog.close()
                return True
            message = dialog.get_message() or ""
            default_text = ""
            if dtype == WebKit.ScriptDialogType.PROMPT:
                try:
                    # WebKit 6.0 name first; get_default_prompt() is the legacy one.
                    if hasattr(dialog, "prompt_get_default_text"):
                        default_text = dialog.prompt_get_default_text() or ""
                    else:
                        default_text = dialog.get_default_prompt() or ""
                except Exception:
                    pass
            rec = _DialogRecord(view, dtype, message, default_text, dialog)
            self.pending.append(rec)
            GLib.timeout_add(DIALOG_GRACE_MS, self._grace_tick, rec)
            return True
        except Exception:
            # Fail open so the page is never left frozen by our own bug.
            return False

    # -- policy ----------------------------------------------------------- #
    def _grace_tick(self, rec):
        if rec.answered:
            self._prune()
            return GLib.SOURCE_REMOVE
        running = bool(getattr(self.window, "is_running", False))
        held_ms = (time.monotonic() - rec.created) * 1000.0
        # Keep holding while an automation may still answer it (the worker
        # thread runs idle callbacks while a page script waits on the dialog,
        # so "Accept Alert" can land mid-click).  Only let go when the run
        # ended or the dialog was never handled for too long.
        if not running or held_ms >= DIALOG_MAX_HOLD_MS:
            self.resolve(rec, accept=True, auto=True)
        else:
            GLib.timeout_add(DIALOG_GRACE_MS, self._grace_tick, rec)
        return GLib.SOURCE_REMOVE

    def resolve(self, rec, accept=True, auto=False):
        if rec.answered:
            return
        rec.answered = True
        dlg = rec.dialog
        try:
            if rec.dtype == WebKit.ScriptDialogType.PROMPT:
                if accept:
                    # The dialog's text is NULL until we write it, so accept()
                    # must set the typed text or the prompt's default.
                    text = rec.typed_text if rec.typed_text is not None else (rec.default_text or "")
                    dlg.prompt_set_text(text)
                # Dismiss: leave the text untouched (NULL) so prompt() yields
                # null in the page, matching WebDriver's dismiss semantics.
                # (prompt_set_text(NULL) is rejected by the introspection.)
            elif rec.dtype == WebKit.ScriptDialogType.CONFIRM:
                dlg.confirm_set_confirmed(bool(accept))
        except Exception as err:
            # Never leave the page blocked: close() below still runs and the
            # failure is reported in the log.
            self._log("Could not configure JavaScript dialog answer: %s" % err)
        finally:
            # close() tells WebKit we are done; without it the page script
            # stays blocked on alert()/confirm()/prompt() forever.
            try:
                dlg.close()
            except Exception as err:
                self._log("Could not close JavaScript dialog: %s" % err)
        if rec in self.pending:
            self.pending.remove(rec)
        rec.expires = time.monotonic() + ALERT_TTL_S
        self.recent.append(rec)
        self._prune()

    def resolve_all(self):
        for rec in list(self.pending):
            self.resolve(rec, accept=True, auto=True)
        self.recent = []

    def reset(self):
        """Forget dialogs from a previous run when a new one starts."""
        self.resolve_all()

    def _prune(self):
        now = time.monotonic()
        self.recent = [r for r in self.recent if r.expires and now <= r.expires]

    def take_alert(self):
        """Return an alert object for the open (or just-answered) dialog."""
        self._prune()
        for rec in self.pending:
            if not rec.answered:
                return BuiltinAlert(self, rec)
        for rec in self.recent:
            if rec.expires and time.monotonic() <= rec.expires:
                return BuiltinAlert(self, rec)
        return None

    def take_open_alert(self):
        """Alert object for a dialog that still waits for an answer."""
        self._prune()
        for rec in self.pending:
            if not rec.answered:
                return BuiltinAlert(self, rec)
        return None


class BuiltinAlert(object):
    """``WebDriverWait(...).until(EC.alert_is_present())`` compatible alert."""

    def __init__(self, broker, rec):
        self._broker = broker
        self._rec = rec

    @property
    def text(self):
        return self._rec.message

    def accept(self):
        self._broker.resolve(self._rec, accept=True)

    def dismiss(self):
        self._broker.resolve(self._rec, accept=False)

    def send_keys(self, value):
        if self._rec.dtype != (WebKit.ScriptDialogType.PROMPT if WebKit else None):
            raise WebDriverException("Only prompt dialogs accept typed text.")
        self._rec.typed_text = (self._rec.typed_text or "") + str(value)


# --------------------------------------------------------------------------- #
# Worker thread -> GTK main loop bridge
# --------------------------------------------------------------------------- #
class _Job(object):
    def __init__(self, fn, label, interruptible):
        self.fn = fn
        self.label = label
        self.interruptible = interruptible
        self.event = threading.Event()
        self.result = None
        self.error = None
        self.abandoned = False


def _run_job(job):
    if not job.abandoned:
        try:
            job.result = job.fn()
        except BaseException as exc:  # re-raised on the waiting worker thread
            job.error = exc
    job.event.set()
    return GLib.SOURCE_REMOVE


def _iter_model(model):
    """Best effort iteration over a GListModel / list / None."""
    if model is None:
        return []
    if isinstance(model, (list, tuple)):
        return list(model)
    get_n_items = getattr(model, "get_n_items", None)
    get_item = getattr(model, "get_item", None)
    if callable(get_n_items) and callable(get_item):
        items = []
        try:
            for i in range(int(get_n_items())):
                item = get_item(i)
                if item is not None:
                    items.append(item)
        except Exception:
            return items
        return items
    try:
        return list(model)
    except TypeError:
        return []


def _obj_get(obj, *names):
    for name in names:
        fn = getattr(obj, name, None)
        if callable(fn):
            try:
                return fn()
            except Exception:
                continue
    return None


def _cookie_to_dict(cookie):
    """Map a WebKit.Cookie (or similar) onto Selenium's cookie dictionary."""
    out = {}
    pairs = (
        ("name", ("get_name", "name")),
        ("value", ("get_value", "value")),
        ("domain", ("get_domain", "domain")),
        ("path", ("get_path", "path")),
    )
    for key, getters in pairs:
        val = _obj_get(cookie, *getters)
        if val is not None:
            out[key] = str(val)
    secure = _obj_get(cookie, "is_secure")
    if secure is not None:
        out["secure"] = bool(secure)
    http_only = _obj_get(cookie, "is_http_only", "get_is_http_only")
    if http_only is not None:
        out["httpOnly"] = bool(http_only)
    same_site = _obj_get(cookie, "get_same_site")
    if same_site is not None:
        nick = getattr(same_site, "value_nick", None) or getattr(same_site, "value_name", None)
        if isinstance(nick, str) and nick.lower() in ("lax", "strict", "none"):
            out["sameSite"] = nick.capitalize()
    expiry = _obj_get(cookie, "get_expiry_date", "get_expires", "get_expiration_date")
    if isinstance(expiry, (int, float)) and expiry > 0:
        try:
            out["expiry"] = int(expiry)
        except (TypeError, ValueError):
            pass
    return out


_FLAG_KEYS = {
    "shift": ("Shift", "ShiftLeft", 16),
    "ctrl": ("Control", "ControlLeft", 17),
    "alt": ("Alt", "AltLeft", 18),
    "meta": ("Meta", "MetaLeft", 91),
}
_CLICK_SEQ = ["pointerover", "mouseover", "pointermove", "mousemove",
              "pointerdown", "mousedown", "pointerup", "mouseup", "click"]
_HOVER_SEQ = ["pointerover", "mouseover", "pointermove", "mousemove"]
_CONTEXT_SEQ = ["pointerover", "mouseover", "pointermove", "mousemove",
                "pointerdown", "mousedown", "pointerup", "mouseup", "contextmenu"]


# --------------------------------------------------------------------------- #
# switch_to.* targets
# --------------------------------------------------------------------------- #
class SwitchTo(object):
    def __init__(self, driver):
        self._driver = driver

    @property
    def alert(self):
        alert = self._driver._broker().take_alert()
        if alert is None:
            raise NoAlertPresentException("No alert is open.")
        return alert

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

    def new_window(self, type_hint="tab"):
        driver = self._driver
        wanted = "window" if str(type_hint).lower() == "window" else "tab"

        def job():
            page = driver.window.create_browser_tab("about:blank", select=True)
            driver._sync_views_main()
            if page is not None:
                for handle, _view, pg in driver._order:
                    if pg is page:
                        driver._current_handle = handle
                        driver._created.add(handle)
                        break
            driver._frame_path = []
            return driver._current_handle

        return driver._submit(job, "open new %s" % wanted)


# --------------------------------------------------------------------------- #
# Elements
# --------------------------------------------------------------------------- #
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
        found = self.find_elements(by, value)
        if not found:
            raise NoSuchElementException("Unable to locate element: {%s: %s}" % (by, value))
        return found[0]

    def find_elements(self, by, value):
        body = (
            "var el = wsGet(%s);\n"
            "var list = wsAll(el, el, %s, %s);\n"
            "return {ok: list.map(function(n) { return wsTok(n); })};"
        ) % (self._token_json(), json.dumps(str(by)), json.dumps(str(value)))
        rows = self._run(body, "find element") or []
        return [BuiltinElement(self._driver, self._handle, row) for row in rows]


# --------------------------------------------------------------------------- #
# The driver
# --------------------------------------------------------------------------- #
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


class BuiltinBrowserDriver(object):
    """WebDriver facade over the embedded WebKitGTK browser panel."""

    IS_BUILTIN = True

    def __init__(self, window):
        self.window = window
        self._views = {}           # handle -> WebKit.WebView
        self._key_to_handle = {}   # id(view) -> handle
        self._order = []           # [(handle, view, page)] in tab order
        self._handle_seq = 0
        self._current_handle = None
        self._frame_path = []
        self._created = set()      # handles opened by the automation itself
        self._closed = False
        self._implicit_wait = 0.0

    # -- configuration / broker ------------------------------------------- #
    def _broker(self):
        broker = getattr(self.window, "_ws_dialog_broker", None)
        if broker is None:
            broker = DialogBroker(self.window)
            try:
                self.window._ws_dialog_broker = broker
            except Exception:
                pass
        return broker

    # -- main-loop bridge -------------------------------------------------- #
    def _submit(self, fn, label="operation", timeout=None, interruptible=True):
        if self._closed:
            raise WebDriverException("The built-in browser session is closed (driver.quit() was called).")
        if timeout is None:
            timeout = JOB_TIMEOUT
        if threading.current_thread() is threading.main_thread():
            # Already on the GTK main thread: run inline instead of deadlocking
            # against our own idle callback.
            return fn()
        job = _Job(fn, label, interruptible)
        GLib.idle_add(_run_job, job)
        deadline = time.monotonic() + timeout
        while not job.event.wait(0.02):
            if job.interruptible and getattr(self.window, "stop_requested", False):
                job.abandoned = True
                raise TimeoutException("Stopped by user while %s" % label)
            if time.monotonic() > deadline:
                job.abandoned = True
                raise TimeoutException("Timed out after %.0fs while %s" % (timeout, label))
        if job.error is not None:
            raise job.error
        return job.result

    @staticmethod
    def _main_context():
        ctx = None
        try:
            ctx = GLib.MainContext.get_thread_default()
        except Exception:
            ctx = None
        return ctx or GLib.MainContext.default()

    def _pump(self, state, keys, timeout, label):
        """Iterate the GTK main loop until `state` gains one of `keys`."""
        ctx = self._main_context()
        deadline = time.monotonic() + timeout
        while not any(k in state for k in keys):
            if getattr(self.window, "stop_requested", False):
                raise TimeoutException("Stopped by user while %s" % label)
            if time.monotonic() > deadline:
                raise TimeoutException("Timed out after %.0fs while %s" % (timeout, label))
            if ctx.pending():
                ctx.iteration(False)
            else:
                time.sleep(0.002)

    def pump_main(self, seconds=0.2):
        """Iterate the GTK main loop for a moment.

        Polling loops (``WebDriverWait``-style) that run on the main thread
        have to keep the loop moving or page timers, loads and dialog signals
        never fire.  On the worker thread this is only a short pause: GTK and
        WebKit may be touched from the main loop alone.
        """
        if threading.current_thread() is not threading.main_thread():
            time.sleep(float(seconds))
            return
        ctx = self._main_context()
        deadline = time.monotonic() + max(0.0, float(seconds))
        while time.monotonic() < deadline:
            if getattr(self.window, "stop_requested", False):
                return
            if ctx.pending():
                ctx.iteration(False)
            else:
                time.sleep(0.005)

    def _run_on(self, view, script, timeout=None, label="JavaScript"):
        if timeout is None:
            timeout = JOB_TIMEOUT
        state = {}
        pw = self.window
        previous = getattr(pw, "_ws_eval_view", None)
        pw._ws_eval_view = view
        try:
            def _callback(source, result, data=None):
                try:
                    state["value"] = view.evaluate_javascript_finish(result)
                except Exception as exc:
                    state["error"] = exc

            view.evaluate_javascript(script, -1, None, None, None, _callback, None)
            self._pump(state, ("value", "error"), timeout, label)
        finally:
            pw._ws_eval_view = previous
        if "error" in state:
            err = state["error"]
            msg = getattr(err, "message", None) or str(err)
            raise WebDriverException("JavaScript error: %s" % msg)
        return _decode(javascript_to_python(state.get("value")))

    def _js_on(self, handle, body, label="JavaScript", timeout=None, missing="window"):
        script = _wrap(body)

        def job():
            _handle, view = self._view_main(handle, missing=missing)
            return self._run_on(view, script, timeout, label)

        return self._submit(job, label, timeout)

    def _js(self, body, label="JavaScript", timeout=None):
        return self._js_on(self._current_handle, body, label, timeout)

    # -- tab bookkeeping (main thread) ------------------------------------- #
    def _sync_views_main(self):
        pw = self.window
        tab_view = getattr(pw, "browser_tab_view", None)
        entries = []
        if tab_view is not None:
            try:
                n_pages = tab_view.get_n_pages()
            except Exception:
                n_pages = 0
            for i in range(n_pages):
                page = tab_view.get_nth_page(i)
                child = page.get_child() if page is not None else None
                if child is not None and hasattr(child, "evaluate_javascript"):
                    entries.append((page, child))

        live = {id(view) for _page, view in entries}
        for handle in list(self._views):
            view = self._views[handle]
            if id(view) not in live:
                self._key_to_handle.pop(id(view), None)
                self._views.pop(handle, None)
                self._created.discard(handle)

        selected_page = None
        if tab_view is not None:
            try:
                selected_page = tab_view.get_selected_page()
            except Exception:
                selected_page = None

        order = []
        selected_handle = None
        for page, view in entries:
            key = id(view)
            handle = self._key_to_handle.get(key)
            if handle is None:
                handle = "builtin-%d" % self._handle_seq
                self._handle_seq += 1
                self._key_to_handle[key] = handle
                self._views[handle] = view
                self._broker().hook(view)
            if page is selected_page:
                selected_handle = handle
            order.append((handle, view, page))
        self._order = order

        if self._current_handle not in self._views:
            self._current_handle = selected_handle or (order[-1][0] if order else None)
            self._frame_path = []
        return order

    def _resolve_current_main(self):
        self._sync_views_main()
        if not self._order:
            pw = self.window
            if not hasattr(pw, "create_browser_tab"):
                raise NoSuchWindowException("The embedded browser panel is not available.")
            pw.create_browser_tab("about:blank", select=True)
            self._sync_views_main()
        if not self._order:
            raise NoSuchWindowException(
                "No embedded browser tab is available (WebKitGTK is missing).")
        view = self._views.get(self._current_handle)
        if view is None:
            self._current_handle = self._order[-1][0]
            view = self._views.get(self._current_handle)
        if view is None:
            raise NoSuchWindowException("No embedded browser tab is available.")
        return self._current_handle, view

    def _view_main(self, handle, missing="window"):
        self._sync_views_main()
        if not handle:
            handle = self._current_handle
        view = self._views.get(handle) if handle else None
        if view is None:
            if missing == "stale":
                raise StaleElementReferenceException(
                    "The element belongs to a tab that is no longer open.")
            raise NoSuchWindowException("No tab is open (handle %r)." % (handle,))
        return handle, view

    def _ensure_visible_main(self):
        pw = self.window
        detached = getattr(pw, "detached_browser_window", None)
        if detached is not None:
            try:
                detached.present()
            except Exception:
                pass
            return
        split = getattr(pw, "overlay_split_view", None)
        if split is not None:
            try:
                if not split.get_show_sidebar():
                    split.set_show_sidebar(True)
            except Exception:
                pass

    # -- lifecycle ---------------------------------------------------------- #
    def startup(self):
        def job():
            self._ensure_visible_main()
            self._sync_views_main()
            self._resolve_current_main()
            self._broker().reset()

        self._submit(job, "attach to the built-in browser")
        try:
            self.window.log_message(
                "Built-in browser driver attached to the embedded browser panel.")
        except Exception:
            pass

    def implicitly_wait(self, seconds):
        try:
            self._implicit_wait = float(seconds)
        except (TypeError, ValueError):
            self._implicit_wait = 0.0

    def set_page_load_timeout(self, seconds):
        self._page_load_timeout = seconds

    def set_script_timeout(self, seconds):
        self._script_timeout = seconds

    # -- navigation ---------------------------------------------------------- #
    @staticmethod
    def _validate_url(url):
        try:
            parse = GLib.Uri.parse
            flags = GLib.UriFlags.NONE
        except AttributeError:
            return
        try:
            parse(url, flags)
        except (AttributeError, TypeError):
            return  # unexpected GLib API: let WebKit decide instead
        except Exception as exc:
            raise WebDriverException("Invalid URL %r (%s)" % (url, exc))

    def _navigate(self, view, action, label, timeout=NAV_TIMEOUT):
        state = {}

        def on_changed(_view, event):
            try:
                if event == WebKit.LoadEvent.FINISHED:
                    state["done"] = True
            except Exception:
                state["done"] = True

        def on_failed(_view, *args):
            for arg in args:
                if isinstance(arg, GLib.Error):
                    state["error"] = arg
            state["done"] = True

        conn = [view.connect("load-changed", on_changed)]
        try:
            conn.append(view.connect("load-failed", on_failed))
        except Exception:
            conn.append(None)
        try:
            action()
            self._pump(state, ("done",), timeout, label)
        finally:
            for cid in conn:
                if cid is not None:
                    try:
                        view.disconnect(cid)
                    except Exception:
                        pass
        err = state.get("error")
        if err is not None:
            raise WebDriverException("%s failed: %s" % (label, getattr(err, "message", err)))

    def get(self, url):
        url = str(url)
        self._validate_url(url)

        def job():
            _handle, view = self._resolve_current_main()
            self._frame_path = []
            self._navigate(view, lambda: view.load_uri(url), "opening %s" % url)

        self._submit(job, "open %s" % url, timeout=NAV_TIMEOUT + JOB_TIMEOUT)

    def back(self):
        def job():
            _handle, view = self._resolve_current_main()
            if view.can_go_back():
                self._frame_path = []
                self._navigate(view, view.go_back, "going back in history")

        self._submit(job, "history back", timeout=NAV_TIMEOUT + JOB_TIMEOUT)

    def forward(self):
        def job():
            _handle, view = self._resolve_current_main()
            if view.can_go_forward():
                self._frame_path = []
                self._navigate(view, view.go_forward, "going forward in history")

        self._submit(job, "history forward", timeout=NAV_TIMEOUT + JOB_TIMEOUT)

    def refresh(self):
        def job():
            _handle, view = self._resolve_current_main()
            if view.get_uri():
                self._frame_path = []
                self._navigate(view, view.reload, "refreshing the page")

        self._submit(job, "refresh page", timeout=NAV_TIMEOUT + JOB_TIMEOUT)

    @property
    def title(self):
        return str(self._js("return {ok: wsEnc(document.title)};", "page title") or "")

    @property
    def current_url(self):
        def job():
            # Let queued load events apply first: on the main thread nothing
            # else is pumping the loop while callers poll.
            self.pump_main(0.02)
            _handle, view = self._resolve_current_main()
            return view.get_uri() or ""

        return self._submit(job, "current URL")

    @property
    def page_source(self):
        return str(self._js(
            "return {ok: wsEnc(document.documentElement ? document.documentElement.outerHTML : '');}",
            "page source") or "")

    # -- finding elements ---------------------------------------------------- #
    def find_element(self, by, value):
        found = self.find_elements(by, value)
        if not found:
            raise NoSuchElementException("Unable to locate element: {%s: %s}" % (by, value))
        return found[0]

    def find_elements(self, by, value):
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

    # -- scripting ----------------------------------------------------------- #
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
        return self._js(body, "execute script")

    def execute_async_script(self, script, *args):
        raise WebDriverException(
            "execute_async_script is not supported by the built-in browser; "
            "use execute_script or an external browser in Settings.")

    def _perform_steps(self, element, steps, label="type text"):
        element = self._as_element(element)
        body = (
            "var el = wsGet(%s);\n"
            "if (wsIsFile(el))\n"
            "  wsErr('fileUpload', 'File inputs cannot be filled by the built-in browser. "
            "Choose an external browser in Settings to upload files.');\n"
            "if (!wsVisible(el)) wsErr('notInteractable', 'Element is not visible.');\n"
            "wsFocus(el);\n"
            "wsPerform(el, %s);\n"
            "return {ok: true};"
        ) % (element._token_json(), json.dumps(steps))
        return self._js_on(element._handle, body, label, missing="stale")

    # -- mouse actions (ActionChains equivalents) ---------------------------- #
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

    # -- screenshots ---------------------------------------------------------- #
    def save_screenshot(self, path):
        def job():
            handle, view = self._resolve_current_main()
            if not hasattr(view, "get_snapshot") or not hasattr(view, "get_snapshot_finish"):
                raise WebDriverException("Screenshots are not supported by this WebKitGTK build.")
            tab_view = getattr(self.window, "browser_tab_view", None)
            page = self._page_for(tab_view, view)
            if tab_view is not None and page is not None and tab_view.get_selected_page() is not page:
                tab_view.set_selected_page(page)
            state = {}

            def _callback(source, result, data=None):
                try:
                    state["value"] = view.get_snapshot_finish(result)
                except Exception as exc:
                    state["error"] = exc

            view.get_snapshot(WebKit.SnapshotRegion.VISIBLE, WebKit.SnapshotOptions.NONE,
                              None, _callback, None)
            self._pump(state, ("value", "error"), 15.0, "screenshot")
            if "error" in state:
                err = state["error"]
                raise WebDriverException("Screenshot failed: %s" % (getattr(err, "message", err),))
            texture = state["value"]
            save = getattr(texture, "save_to_png", None)
            if not callable(save):
                raise WebDriverException("This WebKitGTK build cannot export screenshots to PNG.")
            return bool(save(path))

        return self._submit(job, "screenshot", timeout=20.0)

    # -- cookies ---------------------------------------------------------------- #
    @staticmethod
    def _cookie_manager(view):
        try:
            if hasattr(view, "get_network_session"):
                session = view.get_network_session()
                if session is not None and hasattr(session, "get_cookie_manager"):
                    manager = session.get_cookie_manager()
                    if manager is not None:
                        return manager
            if hasattr(view, "get_context"):
                context = view.get_context()
                if context is not None and hasattr(context, "get_cookie_manager"):
                    return context.get_cookie_manager()
        except Exception:
            return None
        return None

    def _cookies_from_manager(self, view, uri):
        manager = self._cookie_manager(view)
        if manager is None or not hasattr(manager, "get_cookies") \
                or not hasattr(manager, "get_cookies_finish"):
            return None
        state = {}

        def _callback(source, result, data=None):
            try:
                state["value"] = manager.get_cookies_finish(result)
            except Exception as exc:
                state["error"] = exc

        try:
            manager.get_cookies(uri, None, _callback, None)
            self._pump(state, ("value", "error"), 10.0, "read cookies")
        except Exception:
            return None
        if "value" not in state:
            return None
        cookies = [_cookie_to_dict(item) for item in _iter_model(state["value"])]
        return [c for c in cookies if c.get("name")]

    def get_cookies(self):
        def job():
            _handle, view = self._resolve_current_main()
            uri = view.get_uri() or ""
            cookies = None
            if uri and not uri.startswith("about:") and not uri.startswith("data:"):
                cookies = self._cookies_from_manager(view, uri)
            if cookies is None:
                cookies = self._run_on(view, _wrap("return {ok: wsParseCookies()};"),
                                       None, "read cookies")
            return cookies or []

        return self._submit(job, "read cookies")

    def get_cookie(self, name):
        for cookie in self.get_cookies():
            if cookie.get("name") == name:
                return cookie
        return None

    def add_cookie(self, cookie):
        if not isinstance(cookie, dict):
            raise WebDriverException("Cookie must be a dictionary, got %r." % (cookie,))
        name = str(cookie.get("name") or "").strip()
        if not name:
            raise WebDriverException("Cookie must have a 'name'.")
        value = cookie.get("value")
        parts = ["%s=%s" % (name, "" if value is None else value)]
        if cookie.get("domain"):
            parts.append("Domain=%s" % cookie["domain"])
        if cookie.get("path"):
            parts.append("Path=%s" % cookie["path"])
        if cookie.get("secure"):
            parts.append("Secure")
        if cookie.get("httpOnly"):
            parts.append("HttpOnly")
        same_site = cookie.get("sameSite")
        if same_site in ("Strict", "Lax", "None"):
            parts.append("SameSite=%s" % same_site)
        if cookie.get("expiry") is not None:
            try:
                max_age = int(float(cookie["expiry"])) - int(time.time())
                parts.append("Max-Age=%d" % max(0, max_age))
            except (TypeError, ValueError):
                pass
        cookie_str = "; ".join(parts)

        def job():
            _handle, view = self._resolve_current_main()
            uri = view.get_uri() or ""
            if not uri or uri.startswith("about:") or uri.startswith("data:"):
                raise WebDriverException(
                    "Unable to set cookie %r: open a normal page first." % name)
            body = ("document.cookie = %s;\n"
                    "var names = wsParseCookies().map(function(c) { return c.name; });\n"
                    "return {ok: names.indexOf(%s) >= 0};") % (json.dumps(cookie_str), json.dumps(name))
            if not self._run_on(view, _wrap(body), None, "set cookie"):
                raise WebDriverException(
                    "The browser refused cookie %r (check the domain, Secure flag and page scheme)." % name)
            return True

        return self._submit(job, "set cookie")

    def delete_cookie(self, name):
        name = str(name)

        def job():
            _handle, view = self._resolve_current_main()
            body = (
                "var name = %s;\n"
                "var host = location.hostname;\n"
                "var paths = ['/', location.pathname];\n"
                "var dir = location.pathname.replace(/\\/[^\\/]*$/, '');\n"
                "if (dir && paths.indexOf(dir) < 0) paths.push(dir);\n"
                "var domains = ['', '.' + host, host];\n"
                "for (var p = 0; p < paths.length; p++) {\n"
                "  for (var d = 0; d < domains.length; d++) {\n"
                "    var s = name + '=; Max-Age=0; path=' + paths[p];\n"
                "    if (domains[d]) s += '; domain=' + domains[d];\n"
                "    document.cookie = s;\n"
                "  }\n"
                "}\n"
                "var left = 0;\n"
                "wsParseCookies().forEach(function(c) { if (c.name === name) left++; });\n"
                "return {ok: left};"
            ) % json.dumps(name)
            left = self._run_on(view, _wrap(body), None, "delete cookie")
            if left:
                raise WebDriverException(
                    "Cookie %r is still present (it may be HttpOnly; use 'Delete All Cookies')." % name)
            return True

        return self._submit(job, "delete cookie")

    def delete_all_cookies(self):
        def job():
            _handle, view = self._resolve_current_main()
            manager = self._cookie_manager(view)
            if manager is not None and hasattr(manager, "delete_all_cookies"):
                state = {}

                def _callback(source, result, data=None):
                    try:
                        finish = getattr(manager, "delete_all_cookies_finish", None)
                        if callable(finish):
                            finish(result)
                    except Exception:
                        pass
                    state["done"] = True

                try:
                    manager.delete_all_cookies(None, _callback, None)
                    self._pump(state, ("done",), 10.0, "delete cookies")
                except Exception:
                    pass
            body = (
                "var names = wsParseCookies().map(function(c) { return c.name; });\n"
                "for (var i = 0; i < names.length; i++) {\n"
                "  document.cookie = names[i] + '=; Max-Age=0; path=/';\n"
                "  document.cookie = names[i] + '=; Max-Age=0; path=' + location.pathname;\n"
                "}\n"
                "return {ok: wsParseCookies().length};"
            )
            left = self._run_on(view, _wrap(body), None, "delete cookies")
            if left:
                try:
                    self.window.log_message(
                        "WARNING: %d cookie(s) survived the built-in browser's delete-all sweep." % left)
                except Exception:
                    pass
            return True

        return self._submit(job, "delete cookies")

    # -- window management ------------------------------------------------------ #
    def _window_main(self):
        return getattr(self.window, "detached_browser_window", None) or self.window

    def maximize_window(self):
        def job():
            win = self._window_main()
            if hasattr(win, "maximize"):
                win.maximize()

        self._submit(job, "maximize window")

    def minimize_window(self):
        def job():
            win = self._window_main()
            if hasattr(win, "iconify"):
                win.iconify()
            elif hasattr(win, "minimize"):
                win.minimize()

        self._submit(job, "minimize window")

    def fullscreen_window(self):
        def job():
            win = self._window_main()
            if hasattr(win, "fullscreen"):
                win.fullscreen()

        self._submit(job, "fullscreen window")

    def set_window_size(self, width, height):
        width, height = int(width), int(height)

        def job():
            win = self._window_main()
            try:
                if hasattr(win, "is_maximized") and win.is_maximized() and hasattr(win, "unmaximize"):
                    win.unmaximize()
            except Exception:
                pass
            win.set_default_size(width, height)
            try:
                win.resize(width, height)
            except Exception:
                pass

        self._submit(job, "resize window")

    # -- tabs -------------------------------------------------------------------- #
    @property
    def window_handles(self):
        return [handle for handle, _view, _page in self._submit(
            lambda: self._sync_views_main(), "list tabs")]

    @property
    def current_window_handle(self):
        self._submit(lambda: self._sync_views_main(), "current tab")
        if self._current_handle is None:
            raise NoSuchWindowException("No tab is open.")
        return self._current_handle

    @property
    def switch_to(self):
        return SwitchTo(self)

    def wait_for_alert(self, timeout=20.0):
        """Poll until a page dialog is open (``EC.alert_is_present`` equivalent).

        Dialogs that are still pending win over just-answered ones, so a
        follow-up dialog is never masked by the recent-answer grace window;
        an already-answered dialog is still returned after a short grace so a
        late "Accept Alert" no-ops instead of failing the automation.
        """
        timeout = max(0.1, float(timeout))
        start = time.monotonic()
        deadline = start + timeout
        while True:
            broker = self._broker()
            alert = broker.take_open_alert()
            if alert is not None:
                return alert
            now = time.monotonic()
            if now - start >= 0.35:
                late = broker.take_alert()
                if late is not None:
                    return late
            if now >= deadline:
                raise TimeoutException(
                    "No JavaScript dialog was opened within %.1f seconds." % timeout)
            if threading.current_thread() is threading.main_thread():
                self.pump_main(0.1)
            else:
                time.sleep(0.1)

    @staticmethod
    def _page_for(tab_view, view):
        """``Adw.TabView.get_page()`` that stays silent when ``view`` is gone.

        The stock getter asserts (GLib CRITICAL) for children that no longer
        belong to the view, which happens routinely while a close is still
        finishing, so membership is proven first with a page scan.
        """
        if tab_view is None or view is None:
            return None
        try:
            for i in range(tab_view.get_n_pages()):
                # get_nth_page() hands out the Adw.TabPage; its get_child() is
                # the widget get_page() would have been given.
                page = tab_view.get_nth_page(i)
                if page is not None and page.get_child() is view:
                    return page
        except Exception:
            return None
        return None

    @staticmethod
    def _wait_view_gone(tab_view, view, timeout=3.0):
        """Iterate the loop until libadwaita really dropped the tab."""
        deadline = time.monotonic() + timeout
        ctx = GLib.MainContext.default()
        while BuiltinBrowserDriver._page_for(tab_view, view) is not None:
            if time.monotonic() >= deadline:
                return False
            if ctx.pending():
                ctx.iteration(False)
            else:
                time.sleep(0.005)
        return True

    def close(self):
        def job():
            handle, view = self._resolve_current_main()
            tab_view = getattr(self.window, "browser_tab_view", None)
            if tab_view is None:
                raise NoSuchWindowException("The embedded browser panel is not available.")
            page = self._page_for(tab_view, view)
            if page is None:
                raise NoSuchWindowException("The current tab is not available.")
            tab_view.close_page(page)
            self._wait_view_gone(tab_view, view)
            self._created.discard(handle)
            self._sync_views_main()
            self._frame_path = []
            return True

        self._submit(job, "close tab")

    def quit(self):
        if self._closed:
            return
        try:
            def job():
                self._sync_views_main()
                try:
                    self._broker().resolve_all()
                except Exception:
                    pass
                tab_view = getattr(self.window, "browser_tab_view", None)
                if tab_view is not None:
                    for handle in list(self._created):
                        view = self._views.get(handle)
                        if view is None:
                            continue
                        page = self._page_for(tab_view, view)
                        if page is not None:
                            try:
                                tab_view.close_page(page)
                                self._wait_view_gone(tab_view, view, 2.0)
                            except Exception:
                                pass
                self._created.clear()
                self._sync_views_main()
                return True

            self._submit(job, "close browser session", timeout=15.0)
        finally:
            self._closed = True


def create_builtin_driver(parent_window):
    """Attach an automation session to the embedded browser panel."""
    if not HAS_WEBKIT:
        raise RuntimeError(
            "The built-in browser needs WebKitGTK (WebKit 6.0 gir), which is not "
            "available. Install python3-webkit6 or pick an external browser in Settings.")
    driver = BuiltinBrowserDriver(parent_window)
    driver.startup()
    return driver
