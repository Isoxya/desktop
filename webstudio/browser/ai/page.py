# -*- coding: utf-8 -*-
"""Reading the visible page: DOM snapshots, visible text and URLs."""

import json

from webstudio.browser.ai.bridge import evaluate
from webstudio.browser.ai.common import (
    MAX_PAGE_TEXT, BrowserToolError, _assert_prepared_target,
)
from webstudio.browser.ai.target import (
    frame_path, page_state, selected_target,
    target_state,
)


_AI_HELPERS = r"""
function wsEscapeId(v) {
    if (window.CSS && CSS.escape) return CSS.escape(String(v));
    return String(v).replace(/([^a-zA-Z0-9_-])/g, "\\$1");
}
function wsUnique(sel, node) {
    var root = document;
    if (node && node.getRootNode) {
        try { root = node.getRootNode() || document; } catch (e) {}
    }
    if (!root || !root.querySelectorAll) return false;
    try { return root.querySelectorAll(sel).length === 1; }
    catch (e) { return false; }
}
function wsAttrSelector(name, value) {
    var escaped = String(value).replace(/\\/g, "\\\\").replace(/"/g, '\\"');
    return "[" + name + '="' + escaped + '"]';
}
function wsStablePath(el) {
    if (!el || !el.getAttribute) return "";
    var attrs = ["data-testid", "data-test-id", "data-cy", "data-qa",
                 "name", "aria-label", "placeholder", "title"];
    var tag = (el.tagName || "").toLowerCase();
    for (var i = 0; i < attrs.length; i++) {
        var value = el.getAttribute(attrs[i]);
        if (!value) continue;
        var attr = wsAttrSelector(attrs[i], value);
        if (wsUnique(tag + attr, el)) return tag + attr;
        if (wsUnique(attr, el)) return attr;
    }
    return "";
}
function wsCssPath(el) {
    if (!el || el.nodeType !== 1) return "";
    if (el.id && wsUnique("#" + wsEscapeId(el.id), el))
        return "#" + wsEscapeId(el.id);
    var stable = wsStablePath(el);
    if (stable) return stable;
    var parts = [], node = el;
    while (node && node.nodeType === 1 && node !== document.documentElement) {
        if (node.id && wsUnique("#" + wsEscapeId(node.id), node)) {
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
function wsDescribe(el, withText, withRect) {
    var tag = (el.tagName || "").toLowerCase();
    var r = el.getBoundingClientRect();
    var view = el.ownerDocument && el.ownerDocument.defaultView;
    var rec = {
        tag: tag,
        role: wsRole(el),
        name: wsAccName(el),
        selector: wsCssPath(el),
        visible: wsVisible(el),
        disabled: !wsEnabled(el),
        editable: wsEditable(el),
        in_viewport: !!(view && r.bottom >= 0 && r.right >= 0
                        && r.top <= view.innerHeight
                        && r.left <= view.innerWidth)
    };
    try {
        var root = el.getRootNode ? el.getRootNode() : null;
        if (root && root.host) rec.shadow = true;
    } catch (e) {}
    if (withRect) {
        rec.rect = {
            x: Math.round(r.left), y: Math.round(r.top),
            width: Math.round(r.width), height: Math.round(r.height)
        };
    }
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
        if (el.readOnly) rec.readonly = true;
        if (el.required) rec.required = true;
    }
    if (tag === "select") {
        var options = [];
        for (var i = 0; i < el.options.length && i < 50; i++) {
            var option = el.options[i];
            options.push({
                value: String(option.value).slice(0, 120),
                label: wsNorm(option.textContent || option.label || "").slice(0, 120),
                selected: !!option.selected,
                disabled: !!option.disabled
            });
        }
        rec.options = options;
        if (options.length < el.options.length)
            rec.options_truncated = true;
    }
    if (wsSelected(el)) rec.selected = true;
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

_SELECTOR_STRATEGIES = {
    "css": "css selector",
    "css selector": "css selector",
    "cssselector": "css selector",
    "xpath": "xpath",
    "x path": "xpath",
    "shadow css": "shadow css",
    "shadowcss": "shadow css",
    "shadow text": "shadow text",
    "shadowtext": "shadow text",
    "id": "id",
    "name": "name",
    "tag name": "tag name",
    "tagname": "tag name",
    "class name": "class name",
    "classname": "class name",
    "link text": "link text",
    "linktext": "link text",
    "partial link text": "partial link text",
    "partiallinktext": "partial link text",
}


def _selector_by(selector_type):
    value = str(selector_type or "css").strip().lower()
    value = value.replace("_", " ").replace("-", " ")
    value = " ".join(value.split())
    by = _SELECTOR_STRATEGIES.get(value)
    if by is None:
        raise BrowserToolError(
            "selector_type must be one of: css, xpath, shadow_css, "
            "shadow_text, id, name, class_name, tag_name, link_text, "
            "partial_link_text.")
    return by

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
        + "    matches.push(wsDescribe(els[i], true, true));\n"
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
            label="the selector",
            frame_path=frame_path(target))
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
        + "    var hasChildren = el.children.length > 0 || !!el.shadowRoot;\n"
        + "    if (text && text !== rec.name\n"
        + "            && (!hasChildren\n"
        + "                || ['button','a','label','option','summary']\n"
        + "                   .indexOf(tag) >= 0))\n"
        + "        rec.text = text.slice(0, 240);\n"
        + "    if (depth >= A.max_depth) { rec.truncated = true; return rec; }\n"
        + "    var kids = [];\n"
        + "    for (var i = 0; i < el.children.length; i++) {\n"
        + "        var child = wsTree(el.children[i], depth + 1);\n"
        + "        if (child) kids.push(child);\n"
        + "    }\n"
        + "    try {\n"
        + "        var shadow = el.shadowRoot;\n"
        + "        if (shadow) {\n"
        + "            for (var j = 0; j < shadow.children.length; j++) {\n"
        + "                var shadowChild = wsTree(shadow.children[j], depth + 1);\n"
        + "                if (shadowChild) kids.push(shadowChild);\n"
        + "            }\n"
        + "        }\n"
        + "    } catch (e) {}\n"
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
            label="the page structure",
            frame_path=frame_path(target))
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
                      label="the visible text",
                      frame_path=frame_path(target))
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
