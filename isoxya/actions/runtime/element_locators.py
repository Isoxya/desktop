# -*- coding: utf-8 -*-
"""Generate reusable CSS and XPath locators for a set of elements.

The browser hands back element handles, but variables and project files can
only hold plain data.  This module turns each handle into a locator that can
be resolved again later, plus the small amount of record data the extraction
action needs.  The work happens in the page because only the DOM knows the
element's ancestors and siblings.
"""

LOCATOR_DATA_SCRIPT = r"""
var elements = arguments[0] || [];
var names = arguments[1] || [];
var doc = document;

function cssEscape(value) {
    if (window.CSS && window.CSS.escape) {
        return window.CSS.escape(String(value));
    }
    return String(value).replace(/([^a-zA-Z0-9_-])/g, "\\$1");
}

function xpathLiteral(value) {
    value = String(value);
    if (value.indexOf("'") < 0) return "'" + value + "'";
    if (value.indexOf('"') < 0) return '"' + value + '"';
    var parts = value.split("'");
    var out = [];
    for (var i = 0; i < parts.length; i++) {
        if (i > 0) out.push("\"'\"");
        if (parts[i]) out.push("'" + parts[i] + "'");
    }
    return "concat(" + out.join(", ") + ")";
}

function rootOf(element) {
    return element.getRootNode ? element.getRootNode() : doc;
}

function tagOf(element) {
    return String(element.localName || element.tagName || "").toLowerCase();
}

function uniqueId(element, root) {
    var id = element.id;
    if (!id) return "";
    try {
        var matches = root.querySelectorAll("#" + cssEscape(id));
        return matches.length === 1 ? String(id) : "";
    } catch (error) {
        return "";
    }
}

function nthOfType(element, tag) {
    var position = 1;
    for (var sibling = element.previousElementSibling; sibling;
         sibling = sibling.previousElementSibling) {
        if (tagOf(sibling) === tag) position += 1;
    }
    return position;
}

function cssPath(element, root) {
    if (uniqueId(element, root)) return "#" + cssEscape(element.id);
    var parts = [];
    var node = element;
    while (node && node.nodeType === 1) {
        var id = uniqueId(node, root);
        if (id) {
            parts.unshift("#" + cssEscape(id));
            break;
        }
        var tag = tagOf(node);
        var parent = node.parentNode;
        if (!parent || parent.nodeType !== 1) {
            parts.unshift(tag);
            break;
        }
        parts.unshift(tag + ":nth-of-type(" + nthOfType(node, tag) + ")");
        node = parent;
    }
    return parts.join(" > ");
}

function xpathPath(element, root) {
    var parts = [];
    var node = element;
    while (node && node.nodeType === 1) {
        var id = uniqueId(node, root);
        if (id) {
            parts.unshift("*[@id=" + xpathLiteral(id) + "]");
            break;
        }
        var tag = tagOf(node);
        var parent = node.parentNode;
        if (!parent || parent.nodeType !== 1) {
            parts.unshift(tag);
            break;
        }
        parts.unshift(tag + "[" + nthOfType(node, tag) + "]");
        node = parent;
    }
    return "//" + parts.join("/");
}

function textOf(element) {
    var text = element.innerText;
    if (text === undefined || text === null) text = element.textContent;
    return String(text || "").trim();
}

return Array.prototype.map.call(elements, function(element, index) {
    if (!element || element.nodeType !== 1) {
        throw new Error("Get_Elements received an element handle that is no "
                        + "longer attached to the page.");
    }
    var root = rootOf(element);
    if (root !== doc) {
        throw new Error("Get_Elements cannot generate a reusable locator "
                        + "inside a shadow root. Target the shadow host or "
                        + "use a page-level locator instead.");
    }
    var record = {
        index: index,
        css: cssPath(element, root),
        xpath: xpathPath(element, root),
        tag: tagOf(element),
        text: textOf(element),
        attributes: {}
    };
    for (var i = 0; i < names.length; i++) {
        var name = String(names[i] || "").trim();
        if (!name) continue;
        var value = element.getAttribute(name);
        if (value !== null && value !== undefined) {
            record.attributes[name] = String(value).trim();
        }
    }
    return record;
});
"""


def describe_elements(driver, elements, attributes=()):
    """Return CSS/XPath and record data for ``elements`` in page order."""
    elements = list(elements)
    if not elements:
        return []
    names = []
    for name in attributes:
        text = str(name or "").strip()
        if text and text not in names:
            names.append(text)
    data = driver.execute_script(
        LOCATOR_DATA_SCRIPT, elements, names)
    if not isinstance(data, list) or len(data) != len(elements):
        raise RuntimeError(
            "Get_Elements could not describe every matched element.")
    records = []
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise RuntimeError(
                "Get_Elements received an invalid element description.")
        css = str(item.get("css") or "").strip()
        xpath = str(item.get("xpath") or "").strip()
        if not css or not xpath:
            raise RuntimeError(
                "Get_Elements could not generate a reusable locator for an "
                "element.")
        attributes_out = {}
        raw_attributes = item.get("attributes")
        if isinstance(raw_attributes, dict):
            for name, value in raw_attributes.items():
                attributes_out[str(name)] = str(value or "").strip()
        records.append({
            "index": index,
            "css": css,
            "xpath": xpath,
            "tag": str(item.get("tag") or "").strip(),
            "text": str(item.get("text") or "").strip(),
            "attributes": attributes_out,
        })
    return records


__all__ = ["LOCATOR_DATA_SCRIPT", "describe_elements"]
