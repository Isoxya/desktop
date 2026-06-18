# -*- coding: utf-8 -*-
"""Reading the visible page: DOM snapshots, visible text and URLs."""

import json

from webstudio.browser.ai.bridge import evaluate
from webstudio.browser.ai.common import (
    MAX_PAGE_TEXT, BrowserToolError, _assert_prepared_target,
)
from webstudio.browser.ai.target import (
    _page_loading, _tab_label, page_state, selected_target, target_state,
)


_AI_HELPERS = r"""
function wsEscapeId(v) {
    if (window.CSS && CSS.escape) return CSS.escape(String(v));
    return String(v).replace(/([^a-zA-Z0-9_-])/g, "\\$1");
}
function wsUnique(sel) {
    try { return document.querySelectorAll(sel).length === 1; }
    catch (e) { return false; }
}
function wsCssPath(el) {
    if (!el || el.nodeType !== 1) return "";
    if (el.id && wsUnique("#" + wsEscapeId(el.id)))
        return "#" + wsEscapeId(el.id);
    var parts = [], node = el;
    while (node && node.nodeType === 1 && node !== document.documentElement) {
        if (node.id && wsUnique("#" + wsEscapeId(node.id))) {
            parts.unshift("#" + wsEscapeId(node.id));
            break;
        }
        var tag = node.tagName.toLowerCase();
        var parent = node.parentElement;
        if (!parent) { parts.unshift(tag); break; }
        var same = [];
        for (var i = 0; i < parent.children.length; i++) {
            if (parent.children[i].tagName === node.tagName)
                same.push(parent.children[i]);
        }
        if (same.length > 1)
            tag += ":nth-of-type(" + (same.indexOf(node) + 1) + ")";
        parts.unshift(tag);
        node = parent;
    }
    return parts.join(" > ");
}
function wsRole(el) {
    var role = el.getAttribute ? el.getAttribute("role") : null;
    if (role) return wsNorm(role).split(" ")[0];
    var tag = (el.tagName || "").toLowerCase();
    var type = String(el.type || "").toLowerCase();
    if (tag === "a") return el.hasAttribute("href") ? "link" : "text";
    if (tag === "button") return "button";
    if (tag === "select") return el.multiple ? "listbox" : "combobox";
    if (tag === "textarea") return "textbox";
    if (tag === "input") {
        if (type === "checkbox") return "checkbox";
        if (type === "radio") return "radio";
        if (type === "range") return "slider";
        if (type === "button" || type === "submit" || type === "reset"
                || type === "image") return "button";
        if (type === "search") return "searchbox";
        if (type === "file") return "file";
        return "textbox";
    }
    if (/^h[1-6]$/.test(tag)) return "heading";
    if (tag === "img") return "img";
    if (tag === "nav") return "navigation";
    if (tag === "main") return "main";
    if (tag === "header") return "banner";
    if (tag === "footer") return "contentinfo";
    if (tag === "aside") return "complementary";
    if (tag === "form") return "form";
    if (tag === "table") return "table";
    if (tag === "ul" || tag === "ol") return "list";
    if (tag === "li") return "listitem";
    if (tag === "dialog") return "dialog";
    if (tag === "iframe") return "iframe";
    return "";
}
function wsAccName(el) {
    var value = el.getAttribute ? el.getAttribute("aria-label") : null;
    if (value) return wsNorm(value);
    var ids = el.getAttribute ? el.getAttribute("aria-labelledby") : null;
    if (ids) {
        var out = [], parts = ids.split(/\s+/);
        for (var i = 0; i < parts.length; i++) {
            var node = document.getElementById(parts[i]);
            if (node) out.push(wsNorm(node.innerText || node.textContent || ""));
        }
        if (wsNorm(out.join(" "))) return wsNorm(out.join(" "));
    }
    if (el.labels && el.labels.length) {
        var labels = [];
        for (var j = 0; j < el.labels.length; j++)
            labels.push(wsNorm(el.labels[j].innerText
                              || el.labels[j].textContent || ""));
        if (wsNorm(labels.join(" "))) return wsNorm(labels.join(" "));
    }
    var tag = (el.tagName || "").toLowerCase();
    if (tag === "img" || tag === "area" || tag === "input") {
        value = el.getAttribute ? el.getAttribute("alt") : null;
        if (value) return wsNorm(value);
    }
    value = el.getAttribute ? el.getAttribute("title") : null;
    if (value) return wsNorm(value);
    value = el.getAttribute ? el.getAttribute("placeholder") : null;
    if (value) return wsNorm(value);
    var type = String(el.type || "").toLowerCase();
    if (tag === "input" && (type === "button" || type === "submit"
                            || type === "reset") && el.value)
        return wsNorm(el.value);
    if (["button", "a", "summary", "option", "label", "legend",
         "figcaption"].indexOf(tag) >= 0)
        return wsNorm(el.innerText || el.textContent || "").slice(0, 120);
    return "";
}
function wsDescribe(el, withText) {
    var tag = (el.tagName || "").toLowerCase();
    var rec = {
        tag: tag,
        role: wsRole(el),
        name: wsAccName(el),
        selector: wsCssPath(el),
        visible: wsVisible(el),
        disabled: !wsEnabled(el),
        editable: wsEditable(el)
    };
    var type = String(el.type || "").toLowerCase();
    if (type) rec.type = type;
    if (el.id) rec.id = String(el.id);
    var attr = el.getAttribute ? el.getAttribute("name") : null;
    if (attr) rec.name_attr = String(attr).slice(0, 120);
    attr = el.getAttribute ? el.getAttribute("class") : null;
    if (attr) rec.class = wsNorm(attr).slice(0, 120);
    attr = el.getAttribute ? el.getAttribute("href") : null;
    if (attr) {
        try { rec.href = new URL(attr, document.baseURI).href.slice(0, 240); }
        catch (e) { rec.href = String(attr).slice(0, 240); }
    }
    attr = el.getAttribute ? el.getAttribute("placeholder") : null;
    if (attr) rec.placeholder = String(attr).slice(0, 120);
    if (tag === "input" || tag === "textarea" || tag === "select") {
        if (type !== "password" && type !== "file") {
            try {
                if (el.value !== undefined && el.value !== null)
                    rec.value = String(el.value).slice(0, 160);
            } catch (e) {}
        }
        if (tag === "input" && (type === "checkbox" || type === "radio"))
            rec.checked = !!el.checked;
    }
    attr = el.getAttribute ? el.getAttribute("aria-checked") : null;
    if (attr !== null) rec.checked = attr === "true";
    attr = el.getAttribute ? el.getAttribute("aria-expanded") : null;
    if (attr !== null) rec.expanded = attr === "true";
    attr = el.getAttribute ? el.getAttribute("aria-pressed") : null;
    if (attr !== null) rec.pressed = attr === "true";
    if (withText) {
        var text = wsNorm(el.innerText || "");
        if (text && text !== rec.name) rec.text = text.slice(0, 240);
    }
    return rec;
}
"""

def _selector_by(selector_type):
    value = str(selector_type or "css").strip().lower().replace("_", " ")
    if value in ("css", "css selector", "cssselector"):
        return "css selector"
    if value in ("xpath", "x path"):
        return "xpath"
    raise BrowserToolError(
        "selector_type must be \"css\" or \"xpath\".")

def _selector_body(selector, selector_type, max_matches):
    by = _selector_by(selector_type)
    args = {
        "by": by,
        "sel": str(selector),
        "max_matches": int(max_matches),
    }
    return (
        _AI_HELPERS
        + "\nvar A = " + json.dumps(args) + ";\n"
        + "var els = wsAll(document, document, A.by, A.sel);\n"
        + "var matches = [];\n"
        + "for (var i = 0; i < els.length && i < A.max_matches; i++)\n"
        + "    matches.push(wsDescribe(els[i], true));\n"
        + "var visible = 0;\n"
        + "for (var j = 0; j < els.length; j++)\n"
        + "    if (wsVisible(els[j])) visible++;\n"
        + "return {ok: {match_count: els.length, visible_count: visible,\n"
        + "             matches: matches, selector: A.sel,\n"
        + "             selector_type: A.by}};\n"
    )

def describe_selector(window, selector, selector_type="css", max_matches=5,
                     prepared=None, include_page=False):
    """Resolve a selector on the visible tab for a preview or a check."""
    target = selected_target(window)
    _assert_prepared_target(target, prepared)
    try:
        result = evaluate(
            target.view,
            _selector_body(selector, selector_type, max_matches),
            timeout=8.0,
            label="the selector")
    except BrowserToolError:
        raise
    result = result if isinstance(result, dict) else {}
    result["tab"] = target_state(target)
    if include_page:
        result["page"] = page_state(target)
    return result

def _tree_body(max_nodes, max_depth, visible_only):
    args = {
        "max_nodes": max(1, int(max_nodes)),
        "max_depth": max(1, int(max_depth)),
        "visible_only": bool(visible_only),
    }
    return (
        _AI_HELPERS
        + "\nvar A = " + json.dumps(args) + ";\n"
        + "var count = 0, omitted = 0;\n"
        + "function wsTree(el, depth) {\n"
        + "    if (!el || el.nodeType !== 1) return null;\n"
        + "    var tag = (el.tagName || '').toLowerCase();\n"
        + "    if (['script','style','noscript','template','head','meta','link',\n"
        + "         'svg','path','use'].indexOf(tag) >= 0) return null;\n"
        + "    if (A.visible_only && !wsVisible(el)) return null;\n"
        + "    if (count >= A.max_nodes) { omitted++; return null; }\n"
        + "    count++;\n"
        + "    var rec = wsDescribe(el, false);\n"
        + "    var text = wsNorm(el.innerText || '');\n"
        + "    if (text && text !== rec.name\n"
        + "            && (!el.children.length\n"
        + "                || ['button','a','label','option','summary']\n"
        + "                   .indexOf(tag) >= 0))\n"
        + "        rec.text = text.slice(0, 240);\n"
        + "    if (depth >= A.max_depth) { rec.truncated = true; return rec; }\n"
        + "    var kids = [];\n"
        + "    for (var i = 0; i < el.children.length; i++) {\n"
        + "        var child = wsTree(el.children[i], depth + 1);\n"
        + "        if (child) kids.push(child);\n"
        + "    }\n"
        + "    if (kids.length) rec.children = kids;\n"
        + "    return rec;\n"
        + "}\n"
        + "var root = document.body || document.documentElement;\n"
        + "var tree = wsTree(root, 0);\n"
        + "return {ok: {nodes: tree, node_count: count, omitted: omitted,\n"
        + "             max_nodes: A.max_nodes, max_depth: A.max_depth,\n"
        + "             visible_only: A.visible_only}};\n"
    )

def dom_snapshot(window, selector=None, selector_type="css",
                 max_nodes=250, max_depth=10, visible_only=False,
                 prepared=None):
    if selector:
        return describe_selector(
            window, selector, selector_type, max_matches=10,
            prepared=prepared, include_page=True)
    target = selected_target(window)
    _assert_prepared_target(target, prepared)
    try:
        result = evaluate(
            target.view,
            _tree_body(max_nodes, max_depth, visible_only),
            timeout=15.0,
            label="the page structure")
    except BrowserToolError:
        raise
    result = result if isinstance(result, dict) else {}
    result["tab"] = target_state(target)
    result["page"] = page_state(target)
    return result

def visible_text(window, limit=MAX_PAGE_TEXT, prepared=None):
    target = selected_target(window)
    _assert_prepared_target(target, prepared)
    args = {"limit": max(1000, min(int(limit or MAX_PAGE_TEXT), MAX_PAGE_TEXT))}
    body = (
        "var A = " + json.dumps(args) + ";\n"
        + "var text = document.body ? document.body.innerText : '';\n"
        + "text = String(text).replace(/\\n{3,}/g, '\\n\\n');\n"
        + "return {ok: {text: text.slice(0, A.limit), length: text.length,\n"
        + "             truncated: text.length > A.limit}};\n"
    )
    result = evaluate(target.view, body, timeout=12.0,
                      label="the visible text")
    result = result if isinstance(result, dict) else {}
    result["tab"] = target_state(target)
    result["page"] = page_state(target)
    return result

def page_url(window, prepared=None):
    target = selected_target(window)
    _assert_prepared_target(target, prepared)
    result = page_state(target)
    result["tab"] = target_state(target)
    return result
