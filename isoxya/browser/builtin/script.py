# -*- coding: utf-8 -*-
"""JavaScript wrappers, result decoding and page-side helpers."""

import json

from isoxya.browser.builtin.common import (
    ElementNotInteractableException, FileUploadException,
    InvalidSelectorException, JavascriptException, NoAlertPresentException,
    NoSuchElementException, NoSuchFrameException, NoSuchWindowException,
    StaleElementReferenceException, WebDriverException,
)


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
    // Use globalThis so a caller can shadow ``document`` with a frame's
    // document and still resolve the frame path from the top page.
    var doc = globalThis.document, win = globalThis;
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
function wsAddRoot(roots, root) {
    if (root && roots.indexOf(root) < 0) roots.push(root);
}
function wsOpenRoots(scope) {
    var roots = [];
    if (!scope) return roots;
    if (scope.nodeType === 1) {
        wsAddRoot(roots, scope);
        try { wsAddRoot(roots, scope.shadowRoot); } catch (e) {}
    } else {
        wsAddRoot(roots, scope);
    }
    // TreeWalker stops at shadow boundaries, so walk each root's elements and
    // append every open shadow root.  The loop sees the appended roots too,
    // which makes the search recursive for nested components.
    for (var i = 0; i < roots.length; i++) {
        var root = roots[i];
        if (!root || typeof root.querySelectorAll !== "function") continue;
        var elements;
        try { elements = root.querySelectorAll("*"); }
        catch (e) { continue; }
        for (var j = 0; j < elements.length; j++) {
            try { wsAddRoot(roots, elements[j].shadowRoot); } catch (e) {}
        }
    }
    return roots;
}
function wsShadowCss(scope, value) {
    var roots = wsOpenRoots(scope), out = [];
    for (var i = 0; i < roots.length; i++) {
        var root = roots[i];
        if (!root || typeof root.querySelectorAll !== "function") continue;
        try {
            var nodes = root.querySelectorAll(value);
            for (var j = 0; j < nodes.length; j++) out.push(nodes[j]);
        } catch (e) {
            wsErr("invalidSelector", "Invalid CSS selector '" + value + "': " + e.message);
        }
    }
    return out;
}
function wsContains(ancestor, node) {
    // Node.contains() stops at shadow boundaries.  Walk parentNode links and
    // continue through each shadow root's host instead.
    while (node) {
        if (node === ancestor) return true;
        if (node.parentNode) {
            node = node.parentNode;
            continue;
        }
        try { node = node.getRootNode().host || null; }
        catch (e) { node = null; }
    }
    return false;
}
function wsShadowText(scope, value) {
    var roots = wsOpenRoots(scope), out = [], want = wsNorm(value);
    for (var i = 0; i < roots.length; i++) {
        var root = roots[i];
        if (!root || typeof root.querySelectorAll !== "function") continue;
        var nodes = root.querySelectorAll("*");
        for (var j = 0; j < nodes.length; j++) {
            var node = nodes[j];
            var text = node.innerText;
            if (text === undefined) text = node.textContent;
            if (wsNorm(text || "") === want) out.push(node);
        }
    }
    if (out.length > 1) {
        // Keep the deepest matching element.  A button and its text span often
        // share the same text; returning the span avoids selecting a wrapper
        // whose click target is the whole container.
        var deepest = [];
        for (var k = 0; k < out.length; k++) {
            var keep = true;
            for (var m = 0; m < out.length; m++) {
                if (m !== k && wsContains(out[k], out[m])) {
                    keep = false;
                    break;
                }
            }
            if (keep) deepest.push(out[k]);
        }
        out = deepest;
    }
    return out;
}
function wsAll(scope, ctxNode, by, value) {
    var res = [];
    value = String(value);
    if (by === "css selector") {
        try { res = Array.prototype.slice.call(scope.querySelectorAll(value)); }
        catch (e) { wsErr("invalidSelector", "Invalid CSS selector '" + value + "': " + e.message); }
    } else if (by === "shadow css") {
        res = wsShadowCss(scope, value);
    } else if (by === "shadow text") {
        res = wsShadowText(scope, value);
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
function wsNodeAt(doc, x, y) {
    doc = doc || globalThis.document;
    x = Number(x); y = Number(y);
    if (!isFinite(x) || !isFinite(y))
        wsErr("invalidArgument", "Coordinates must be finite numbers.");
    var node = null;
    try { node = doc.elementFromPoint(x, y); } catch (e) { node = null; }
    if (!node) {
        var view = doc.defaultView || globalThis;
        x = Math.min(Math.max(x, 0), Math.max(0, (view.innerWidth || 1) - 1));
        y = Math.min(Math.max(y, 0), Math.max(0, (view.innerHeight || 1) - 1));
        try { node = doc.elementFromPoint(x, y); } catch (e) { node = null; }
    }
    return node || doc.body || doc.documentElement;
}
function wsMouseAt(doc, x, y, seq, opts) {
    var node = wsNodeAt(doc, x, y);
    opts = opts || {};
    if (opts.focus) wsFocus(node);
    opts.at = {x: Number(x), y: Number(y)};
    opts.scroll = false;
    wsMouse(node, seq, opts);
    return node;
}
function wsMouse(node, seq, opts) {
    opts = opts || {};
    var d = node.ownerDocument, view = d.defaultView;
    if (opts.scroll !== false) wsScroll(node);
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

_JS_ASYNC_WRAP = (
    "%s\n"
    "var A = %s;\n"
    "try {\n"
    "  var __f = wsCtx(%s);\n"
    "  var __settled = false;\n"
    "  var __resolve;\n"
    "  var __gate = new Promise(function(resolve) { __resolve = resolve; });\n"
    "  function __done(value) {\n"
    "    if (__settled) return;\n"
    "    __settled = true;\n"
    "    __resolve({ok: wsEnc(value)});\n"
    "  }\n"
    "  var __user = async function() {\n"
    "    var document = __f.doc, window = __f.win, location = __f.win.location;\n"
    "    %s\n"
    "  };\n"
    "  var __args = wsDec(A);\n"
    "  __args.push(__done);\n"
    "  var __ret = await __user.apply(null, __args);\n"
    "  if (__ret !== undefined) return {ok: wsEnc(__ret)};\n"
    "  return await __gate;\n"
    "} catch (e) {\n"
    "  return {e: {code: (e && e.__code) ? e.__code : \"javascriptError\",\n"
    "              msg: String((e && e.message !== undefined && e.message !== null) ? e.message : e)}};\n"
    "}\n"
)

_JS_EXCEPTIONS = {
    "noSuchElement": NoSuchElementException,
    "stale": StaleElementReferenceException,
    "noSuchFrame": NoSuchFrameException,
    "invalidSelector": InvalidSelectorException,
    "notInteractable": ElementNotInteractableException,
    "noAlert": NoAlertPresentException,
    "noSuchWindow": NoSuchWindowException,
    "fileUpload": FileUploadException,
    "invalidArgument": WebDriverException,
    "javascriptError": JavascriptException,
}

def _wrap(body):
    """Wrap a JS statement body so page errors come back as protocol data."""
    return _JS_WRAP % (_JS_HELPERS, body)


def _wrap_async(body, args_json="[]", frame_path=None):
    """Wrap a body for WebKit's async function runner.

    The callback passed as the last argument mirrors the Selenium async-script
    contract.  A returned promise or value is also accepted, which keeps the
    action code backend-neutral and lets page code use modern ``await``.
    """
    return _JS_ASYNC_WRAP % (
        _JS_HELPERS, args_json, json.dumps(list(frame_path or [])), body)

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
