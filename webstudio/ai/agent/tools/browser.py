# -*- coding: utf-8 -*-
"""The browser tools the agent calls through the embedded browser bridge."""

import json

from webstudio.ai.agent.tools.common import (
    ToolError, _BROWSER_ACTIONS, _BROWSER_WAIT_CONDITIONS,
    _BROWSER_WAIT_STATES, _as_bool, _json_result, _trim_tree_result,
)
from webstudio.ai.agent.tools import browser_pass2

_BROWSER_JSON_LIMIT = 12000

_SELECTOR_LABELS = {
    "css selector": "CSS",
    "xpath": "XPath",
    "shadow css": "Shadow CSS",
    "shadow text": "Shadow text",
    "id": "ID",
    "name": "name",
    "class name": "class name",
    "tag name": "tag name",
    "link text": "link text",
    "partial link text": "partial link text",
}

def _browser_module():
    from webstudio.browser.ai import interface
    return interface

def _element_line(match):
    if not isinstance(match, dict):
        return "an element"
    parts = ["<%s>" % (match.get("tag") or "element")]
    role = str(match.get("role") or "").strip()
    if role:
        parts.append("role=%s" % role)
    name = str(match.get("name") or "").strip()
    if name:
        parts.append('"%s"' % name[:80])
    flags = []
    if not match.get("visible", True):
        flags.append("hidden")
    if match.get("disabled"):
        flags.append("disabled")
    if match.get("checked"):
        flags.append("checked")
    if match.get("in_viewport") is False:
        flags.append("outside viewport")
    if flags:
        parts.append("(%s)" % ", ".join(flags))
    return " ".join(parts)

def _tab_line(entry):
    if not isinstance(entry, dict):
        return "the visible tab"
    return "#%s \"%s\"" % (entry.get("index", "?"),
                           entry.get("title") or entry.get("url")
                           or "New Tab")

def _browser_detail(target, extra=""):
    detail = "Tab #%s \"%s\" — %s (profile: %s)" % (
        _tab_index_of(target),
        target.get("title") or "New Tab",
        target.get("url") or "about:blank",
        target.get("profile") or "unknown")
    if extra:
        detail += "\n" + extra
    return detail

def _tab_index_of(target):
    return target.get("index", "?") if isinstance(target, dict) else "?"

def _selector_label(ai_tools, selector_type):
    by = ai_tools.selector_by(selector_type)
    return _SELECTOR_LABELS.get(by, by.title())

def _prepare_browser(window, name, arguments, browser_anchor=None):
    ai_tools = _browser_module()
    try:
        gate = ai_tools.gate(window, name, arguments, browser_anchor)
        if gate is not None:
            gate["tool"] = name
            gate["arguments"] = arguments
            return gate

        if name == "browser_tabs":
            return {
                "tool": name,
                "kind": "browser_read",
                "summary": "Open browser tabs",
                "arguments": arguments,
                "anchor": browser_anchor,
            }

        target = ai_tools.selected_target(window)
        base = {
            "tab_id": target.tab_id,
            "profile": target.profile,
            "anchor": browser_anchor,
        }
        state = ai_tools.target_state(target)
        state["index"] = _tab_index_for(window, target.tab_id)

        if name == "browser_dom":
            selector = str(arguments.get("selector") or "").strip()
            if selector:
                ai_tools.selector_by(arguments.get("selector_type"))
                summary = "DOM matches \"%s\" on %s" % (
                    selector, _tab_line(state))
            else:
                summary = "Page structure of %s" % _tab_line(state)
            return dict(base, tool=name, kind="browser_read",
                        summary=summary, arguments=arguments)

        if name == "browser_visible":
            return dict(base, tool=name, kind="browser_read",
                        summary="Visible text of %s" % _tab_line(state),
                        arguments=arguments)

        if name == "browser_url":
            return dict(base, tool=name, kind="browser_read",
                        summary="Current browser URL",
                        arguments=arguments)

        if name == "browser_wait":
            return _prepare_browser_wait(arguments, base, state, ai_tools)

        if name == "browser_frame_action":
            return browser_pass2.prepare_frame_action(
                window, arguments, base, state, ai_tools)

        if name == "browser_dialog":
            return browser_pass2.prepare_dialog(
                window, arguments, base, state)

        if name == "browser_screenshot":
            return browser_pass2.prepare_screenshot(
                window, arguments, base, state, ai_tools)

        if name == "browser_download":
            return browser_pass2.prepare_download(
                window, arguments, base, state)

        if name == "browser_action":
            return _prepare_browser_action(
                window, arguments, base, state, ai_tools)

        if name == "browser_tab_action":
            return _prepare_tab_action(
                window, arguments, base, state, ai_tools)

        raise ToolError("There is no tool called \"%s\"." % name)
    except ai_tools.BrowserToolError as exc:
        raise ToolError(str(exc))

def _tab_index_for(window, tab_id):
    try:
        for entry in _browser_module().list_tabs(window).get("tabs", []):
            if entry.get("id") == tab_id:
                return entry.get("index")
    except Exception:
        pass
    return "?"

def _prepare_browser_wait(arguments, base, state, ai_tools):
    condition = str(arguments.get("condition") or "selector").strip().lower()
    if condition not in _BROWSER_WAIT_CONDITIONS:
        raise ToolError(
            "browser_wait needs condition to be one of: %s."
            % ", ".join(_BROWSER_WAIT_CONDITIONS))
    selector = str(arguments.get("selector") or "").strip()
    selector_type = str(arguments.get("selector_type") or "css").strip()
    if selector:
        ai_tools.selector_by(selector_type)
    wait_state = str(arguments.get("state") or "visible").strip().lower()
    if wait_state not in _BROWSER_WAIT_STATES:
        raise ToolError(
            "browser_wait state must be one of: %s."
            % ", ".join(_BROWSER_WAIT_STATES))
    if condition == "selector" and not selector:
        raise ToolError(
            "browser_wait with condition=\"selector\" needs a selector.")
    text = str(arguments.get("text") or "")
    if condition in ("text", "url_contains", "title_contains") and not text:
        raise ToolError(
            "browser_wait with condition=\"%s\" needs text." % condition)
    value = str(arguments.get("value") or "complete").strip()
    try:
        timeout = float(arguments.get("timeout", 10))
    except (TypeError, ValueError):
        raise ToolError("browser_wait timeout must be a number of seconds.")
    timeout = max(0.1, min(60.0, timeout))
    try:
        seconds = float(arguments.get("seconds", 1))
    except (TypeError, ValueError):
        raise ToolError("browser_wait seconds must be a number.")
    seconds = max(0.0, min(60.0, seconds))

    if condition == "time":
        summary = "Wait %s seconds on %s" % (
            ("%g" % seconds), _tab_line(state))
    elif condition == "selector":
        summary = 'Wait for %s selector "%s" on %s' % (
            wait_state, selector, _tab_line(state))
    elif condition in ("text", "url_contains", "title_contains"):
        summary = 'Wait for %s to contain "%s" on %s' % (
            condition.replace("_", " "), text[:80], _tab_line(state))
    elif condition == "not_loading":
        summary = "Wait for %s to finish loading" % _tab_line(state)
    else:
        summary = 'Wait for ready state "%s" on %s' % (
            value, _tab_line(state))

    spec = {
        "condition": condition,
        "selector": selector,
        "selector_type": selector_type,
        "state": wait_state,
        "text": text,
        "value": value,
        "timeout": timeout,
        "seconds": seconds,
    }
    return dict(
        base,
        tool="browser_wait",
        kind="browser_read",
        summary=summary,
        arguments=arguments,
        wait=spec,
    )

def _prepare_browser_action(window, arguments, base, state, ai_tools):
    op = str(arguments.get("op") or "").strip().lower()
    if op not in _BROWSER_ACTIONS:
        raise ToolError(
            "browser_action needs op to be one of: %s."
            % ", ".join(_BROWSER_ACTIONS))
    if op == "evaluate":
        return browser_pass2.prepare_evaluate_action(
            window, arguments, base, state)
    selector = str(arguments.get("selector") or "").strip()
    selector_type = str(arguments.get("selector_type") or "css").strip()
    if selector:
        ai_tools.selector_by(selector_type)
    selector_ops = ("click", "type", "select", "hover", "double_click",
                    "right_click", "drag")
    if op in selector_ops and not selector:
        raise ToolError(
            "browser_action with op=\"%s\" needs a selector." % op)

    action = {
        "op": op,
        "selector": selector,
        "selector_type": selector_type,
        "text": "",
        "value": "",
        "key": "",
        "amount": 600,
        "clear": _as_bool(arguments.get("clear")),
        "modifiers": browser_pass2.prepare_modifiers(arguments),
        "url": "",
    }

    if op == "type":
        text = arguments.get("text")
        if not isinstance(text, str):
            raise ToolError("browser_action with op=\"type\" needs text.")
        action["text"] = text
    elif op == "select":
        value = arguments.get("value")
        if value is None or str(value) == "":
            raise ToolError(
                "browser_action with op=\"select\" needs the option value.")
        action["value"] = str(value)
    elif op == "press_key":
        key, key_code, key_code_string, key_modifiers = ai_tools.key_info(
            arguments.get("key"))
        action["key"] = key
        action["key_code"] = key_code
        action["key_code_string"] = key_code_string
        for name in key_modifiers:
            if name not in action["modifiers"]:
                action["modifiers"].append(name)
    elif op == "scroll":
        amount = arguments.get("amount", 600)
        try:
            amount = int(amount)
        except Exception:
            raise ToolError("scroll amount must be an integer.")
        if amount == 0:
            raise ToolError("scroll amount cannot be 0.")
        action["amount"] = amount
    elif op == "open_url":
        action["url"] = ai_tools.clean_url(arguments.get("url"))

    match = None
    if selector:
        described = ai_tools.describe_selector(
            window, selector, selector_type, max_matches=5)
        if (described.get("tab") or {}).get("id") != base.get("tab_id"):
            raise ToolError(
                "The visible browser tab changed while the tool was being "
                "prepared. Try again.")
        count = int(described.get("match_count") or 0)
        if count == 0:
            raise ToolError(
                "The selector \"%s\" matches no element on the visible tab."
                % selector)
        if count > 1:
            examples = "; ".join(
                _element_line(item)
                for item in described.get("matches", [])[:5])
            raise ToolError(
                "The selector \"%s\" matches %d elements, so the action is "
                "ambiguous. Use a selector that matches exactly one element. "
                "Matches: %s" % (selector, count, examples))
        match = (described.get("matches") or [None])[0]
        if not isinstance(match, dict):
            raise ToolError(
                "The selector \"%s\" could not be described. Read the page "
                "again and try a different selector." % selector)
        if not match.get("visible"):
            raise ToolError(
                "The element matched by \"%s\" is not visible on the page."
                % selector)
        if (op in ("click", "type", "select", "double_click",
                   "right_click") and match.get("disabled")):
            raise ToolError(
                "The element matched by \"%s\" is disabled." % selector)
        if op == "select" and str(match.get("tag") or "") != "select":
            raise ToolError(
                "The selector \"%s\" matches <%s>, not a select control."
                % (selector, match.get("tag") or "element"))
        if (op in ("click", "press_key", "double_click", "right_click")
                and str(match.get("type") or "") == "file"):
            raise ToolError(
                "The selector \"%s\" matches a file input, which the "
                "built-in browser cannot use." % selector)
        if op == "type" and not match.get("editable", True):
            raise ToolError(
                "The element matched by \"%s\" cannot take text." % selector)

    if op == "drag":
        return browser_pass2.prepare_drag_action(
            window, arguments, base, state, ai_tools, match)

    if op == "open_url":
        summary = "Open %s in the visible tab" % action["url"]
    elif op == "click":
        summary = "Click %s" % _element_line(match)
    elif op == "hover":
        summary = "Hover over %s" % _element_line(match)
    elif op == "double_click":
        summary = "Double-click %s" % _element_line(match)
    elif op == "right_click":
        summary = "Right-click %s" % _element_line(match)
    elif op == "type":
        summary = "Type into %s" % _element_line(match)
    elif op == "select":
        summary = "Select \"%s\" in %s" % (
            action["value"], _element_line(match))
    elif op == "press_key":
        summary = "Press %s" % action["key"]
        if match:
            summary += " on %s" % _element_line(match)
    else:
        summary = "Scroll the page %s" % (
            "down" if action["amount"] > 0 else "up")
        if match:
            summary = "Scroll to %s" % _element_line(match)

    extra = []
    if selector:
        extra.append("Selector (%s): %s" % (
            _selector_label(ai_tools, selector_type), selector))
        extra.append("Element: %s" % _element_line(match))
    if op == "type":
        if str((match or {}).get("type") or "") == "password":
            shown = "[hidden]"
        else:
            shown = action["text"].replace("\r", "\\r").replace("\n", "\\n")
            if len(shown) > 160:
                shown = shown[:160] + "…"
        extra.append('Text: "%s"' % shown)
        if action["clear"]:
            extra.append("The field is cleared first.")
    detail = _browser_detail(state, "\n".join(extra))
    warning = ""
    if op == "open_url":
        warning = ("This navigates the visible tab away from its current "
                   "page.")
    elif op in ("click", "double_click"):
        warning = "The page may navigate or change after the click."
    elif op == "right_click":
        warning = "A context menu or page change may appear."
    elif op == "hover":
        warning = "Hovering may reveal a menu or change the page."

    return dict(
        base,
        tool="browser_action",
        kind="browser_write",
        summary=summary,
        detail=detail,
        warning=warning,
        arguments=arguments,
        action=action,
    )

def _prepare_tab_action(window, arguments, base, state, ai_tools):
    op = str(arguments.get("op") or "").strip().lower()
    if op not in ("switch", "open", "close"):
        raise ToolError(
            "browser_tab_action needs op to be switch, open, or close.")

    if op == "switch":
        tab_id = str(arguments.get("tab") or "").strip()
        if not tab_id:
            raise ToolError(
                "browser_tab_action with op=\"switch\" needs tab=<id> from "
                "browser_tabs.")
        listing = ai_tools.list_tabs(window)
        entry = next(
            (item for item in listing.get("tabs", [])
             if item.get("id") == tab_id), None)
        if entry is None:
            names = ", ".join(
                "%s (%s)" % (item.get("id"), _tab_line(item))
                for item in listing.get("tabs", []) if item.get("id"))
            raise ToolError(
                "There is no open tab with the id \"%s\". Open tabs: %s."
                % (tab_id, names or "none"))
        detail = "Switch from %s to %s\n%s\nProfile: %s" % (
            _tab_line(state), _tab_line(entry),
            entry.get("url") or "about:blank",
            entry.get("profile") or "unknown")
        return dict(
            base,
            tool="browser_tab_action",
            kind="browser_control",
            summary="Switch the visible tab to %s" % _tab_line(entry),
            detail=detail,
            arguments=arguments,
            tab_op="switch",
            target_tab_id=tab_id,
        )

    if op == "open":
        url = ""
        if arguments.get("url"):
            url = ai_tools.clean_url(arguments.get("url"))
        summary = ("Open a new tab in profile \"%s\"" % state.get("profile")
                   if not url else "Open a new tab at %s" % url)
        detail = ("The new tab joins the visible tab's profile (%s) and is "
                  "selected immediately." % (state.get("profile") or "unknown"))
        return dict(
            base,
            tool="browser_tab_action",
            kind="browser_control",
            summary=summary,
            detail=detail,
            arguments=arguments,
            tab_op="open",
            url=url,
        )

    listing = ai_tools.list_tabs(window)
    if int(listing.get("tab_count") or 0) <= 1:
        raise ToolError(
            "The visible tab is the only open tab, so it cannot be closed.")
    return dict(
        base,
        tool="browser_tab_action",
        kind="browser_write",
        summary="Close the visible tab %s" % _tab_line(state),
        detail=_browser_detail(state),
        warning=("The tab will be closed and its page state will be lost. "
                 "Only the visible tab can be closed."),
        arguments=arguments,
        tab_op="close",
    )

def browser_gate_accepted(gate_payload, answer):
    """True when the user's answer lets the gated tool continue."""
    return _browser_module().gate_accepted(gate_payload, answer)

def resolve_browser_gate(window, gate_payload):
    """Open the browser or switch back, as the user chose."""
    ai_tools = _browser_module()
    try:
        ai_tools.resolve_gate(window, gate_payload)
    except ai_tools.BrowserToolError as exc:
        raise ToolError(str(exc))

def _fit_browser_text(result, limit=_BROWSER_JSON_LIMIT):
    """Trim visible text until its JSON result fits the browser budget.

    JSON escapes newlines and quotes, so a 10,000 character page can be much
    larger on the wire.  Keep the result structured instead of letting the
    generic encoder turn it into an opaque preview string.
    """
    if not isinstance(result, dict):
        return result
    text = result.get("text")
    if not isinstance(text, str) or not text:
        return result
    try:
        encoded = json.dumps(result, ensure_ascii=False, default=str)
    except Exception:
        return result
    if len(encoded) <= limit:
        return result
    low, high = 0, len(text)
    best = 0
    while low <= high:
        middle = (low + high) // 2
        candidate = dict(result)
        candidate["text"] = text[:middle]
        candidate["truncated"] = True
        candidate["returned_chars"] = middle
        try:
            size = len(json.dumps(
                candidate, ensure_ascii=False, default=str))
        except Exception:
            size = limit + 1
        if size <= limit:
            best = middle
            low = middle + 1
        else:
            high = middle - 1
    trimmed = dict(result)
    trimmed["text"] = text[:best]
    trimmed["truncated"] = True
    trimmed["returned_chars"] = best
    return trimmed

def _fit_browser_matches(result, limit=_BROWSER_JSON_LIMIT):
    """Keep a selector result valid JSON when its matches are very large."""
    if not isinstance(result, dict):
        return result
    matches = result.get("matches")
    if not isinstance(matches, list) or not matches:
        return result
    try:
        encoded = json.dumps(result, ensure_ascii=False, default=str)
    except Exception:
        return result
    if len(encoded) <= limit:
        return result
    low, high = 0, len(matches)
    best = 0
    while low <= high:
        middle = (low + high) // 2
        candidate = dict(result)
        candidate["matches"] = matches[:middle]
        candidate["truncated"] = True
        candidate["returned_matches"] = middle
        try:
            size = len(json.dumps(
                candidate, ensure_ascii=False, default=str))
        except Exception:
            size = limit + 1
        if size <= limit:
            best = middle
            low = middle + 1
        else:
            high = middle - 1
    trimmed = dict(result)
    trimmed["matches"] = matches[:best]
    trimmed["truncated"] = True
    trimmed["returned_matches"] = best
    return trimmed

def _browser_anchor_result(result, anchor):
    return {
        "ok": True,
        "content": _json_result(result, _BROWSER_JSON_LIMIT),
        "browser_anchor_set": True,
        "browser_anchor": anchor,
    }

def _execute_browser(window, prepared):
    ai_tools = _browser_module()
    name = str(prepared.get("tool") or "")
    arguments = prepared.get("arguments")
    if not isinstance(arguments, dict):
        arguments = {}
    try:
        if name == "browser_tabs":
            result = ai_tools.list_tabs(window)
            result["anchor"] = prepared.get("anchor")
            return {
                "ok": True,
                "content": _json_result(result, _BROWSER_JSON_LIMIT),
            }

        if name == "browser_dom":
            try:
                max_nodes = int(arguments.get("max_nodes", 250))
            except Exception:
                max_nodes = 250
            try:
                max_depth = int(arguments.get("max_depth", 10))
            except Exception:
                max_depth = 10
            result = ai_tools.dom_snapshot(
                window,
                selector=str(arguments.get("selector") or "").strip() or None,
                selector_type=str(arguments.get("selector_type") or "css"),
                max_nodes=max(1, min(max_nodes, 800)),
                max_depth=max(1, min(max_depth, 30)),
                visible_only=_as_bool(arguments.get("visible_only")),
                prepared=prepared,
            )
            result = _trim_tree_result(result, _BROWSER_JSON_LIMIT)
            result = _fit_browser_matches(result, _BROWSER_JSON_LIMIT)
            return _browser_anchor_result(
                result, (result.get("tab") or {}).get("id"))

        if name == "browser_visible":
            try:
                limit = int(arguments.get("limit", ai_tools.MAX_PAGE_TEXT))
            except Exception:
                limit = ai_tools.MAX_PAGE_TEXT
            result = ai_tools.visible_text(
                window, limit=limit, prepared=prepared)
            result = _fit_browser_text(result, _BROWSER_JSON_LIMIT)
            return _browser_anchor_result(
                result, (result.get("tab") or {}).get("id"))

        if name == "browser_url":
            result = ai_tools.page_url(window, prepared=prepared)
            return _browser_anchor_result(
                result, (result.get("tab") or {}).get("id"))

        if name == "browser_wait":
            spec = prepared.get("wait")
            if not isinstance(spec, dict):
                raise ai_tools.BrowserToolError(
                    "The wait was not prepared correctly.")
            result = ai_tools.wait_for(window, spec, prepared)
            return _browser_anchor_result(
                result, (result.get("tab") or {}).get("id"))

        if name == "browser_frame_action":
            return browser_pass2.execute_frame(window, prepared)

        if name == "browser_dialog":
            return browser_pass2.execute_dialog(window, prepared)

        if name == "browser_screenshot":
            return browser_pass2.execute_screenshot(window, prepared)

        if name == "browser_download":
            return browser_pass2.execute_download(window, prepared)

        if name == "browser_action":
            action = prepared.get("action")
            if not isinstance(action, dict):
                raise ai_tools.BrowserToolError(
                    "The browser action was not prepared correctly.")
            result = ai_tools.run_action(window, action, prepared)
            return _browser_anchor_result(
                result, (result.get("tab") or {}).get("id"))

        if name == "browser_tab_action":
            op = str(prepared.get("tab_op") or "")
            if op == "switch":
                target = ai_tools.switch_to(
                    window, str(prepared.get("target_tab_id") or ""))
                result = {"switched_to": ai_tools.target_state(target)}
            elif op == "open":
                target = ai_tools.open_tab(
                    window, str(prepared.get("url") or "") or None)
                result = {"opened": ai_tools.target_state(target)}
            elif op == "close":
                target = ai_tools.close_visible(window, prepared)
                result = {"closed": True,
                          "selected": ai_tools.target_state(target)}
            else:
                raise ai_tools.BrowserToolError(
                    "The tab action was not prepared correctly.")
            anchor = ai_tools.target_state(target).get("id")
            return _browser_anchor_result(result, anchor)

        raise ai_tools.BrowserToolError(
            "There is no browser tool called \"%s\"." % name)
    except ai_tools.BrowserToolError as exc:
        return {
            "ok": False,
            "content": str(exc),
            "browser_anchor_set": True,
            "browser_anchor": None,
        }
