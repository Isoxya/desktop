# -*- coding: utf-8 -*-
"""Preparation and execution for the second-pass browser tools."""

from webstudio.ai.agent.tools.common import ToolError


def _element_line(match):
    from webstudio.ai.agent.tools.browser import _element_line as line
    return line(match)


def _browser_detail(state, extra=""):
    from webstudio.ai.agent.tools.browser import _browser_detail as detail
    return detail(state, extra)


def _selector_label(ai_tools, selector_type):
    from webstudio.ai.agent.tools.browser import _selector_label as label
    return label(ai_tools, selector_type)


def _selector_match(window, ai_tools, base, selector, selector_type, label):
    selector = str(selector or "").strip()
    if not selector:
        raise ToolError("%s needs a selector." % label)
    described = ai_tools.describe_selector(
        window, selector, selector_type or "css", max_matches=5)
    if (described.get("tab") or {}).get("id") != base.get("tab_id"):
        raise ToolError(
            "The visible browser tab changed while the tool was being "
            "prepared. Try again.")
    count = int(described.get("match_count") or 0)
    if count == 0:
        raise ToolError(
            "The %s selector \"%s\" matches no element on the visible tab."
            % (label, selector))
    if count > 1:
        examples = "; ".join(
            _element_line(item)
            for item in described.get("matches", [])[:5])
        raise ToolError(
            "The %s selector \"%s\" matches %d elements. Use a selector "
            "that matches exactly one element. Matches: %s"
            % (label, selector, count, examples))
    match = (described.get("matches") or [None])[0]
    if not isinstance(match, dict):
        raise ToolError(
            "The %s selector \"%s\" could not be described. Read the page "
            "again and try a different selector." % (label, selector))
    if not match.get("visible"):
        raise ToolError(
            "The element matched by \"%s\" is not visible." % selector)
    return selector, match


# -- frame ----------------------------------------------------------------- #

def prepare_frame_action(window, arguments, base, state, ai_tools):
    op = str(arguments.get("op") or "switch").strip().lower()
    if op not in ("switch", "parent", "main", "list"):
        raise ToolError(
            "browser_frame_action needs op to be switch, parent, main, or "
            "list.")
    if op == "list":
        return dict(base, tool="browser_frame_action", kind="browser_read",
                    summary="List the page's frames", arguments=arguments,
                    frame_op="list")
    if op in ("parent", "main"):
        summary = ("Leave the current frame" if op == "parent"
                   else "Return to the top page")
        return dict(base, tool="browser_frame_action",
                    kind="browser_control", summary=summary,
                    detail=_browser_detail(state), arguments=arguments,
                    frame_op=op)
    selector = str(arguments.get("selector") or "").strip()
    index = arguments.get("index")
    name = str(arguments.get("name") or "").strip()
    if not selector and index in (None, "") and not name:
        raise ToolError(
            "browser_frame_action with op=\"switch\" needs selector, index, "
            "or name. Use op=\"list\" to see the frames.")
    selector_type = str(arguments.get("selector_type") or "css")
    match = None
    if selector:
        selector, match = _selector_match(
            window, ai_tools, base, selector, selector_type, "frame")
        if str(match.get("tag") or "") not in ("iframe", "frame"):
            raise ToolError(
                "The selector \"%s\" matches <%s>, not an iframe or frame."
                % (selector, match.get("tag") or "element"))
    if index not in (None, ""):
        try:
            index = int(index)
        except (TypeError, ValueError):
            raise ToolError("frame index must be a whole number.")
        if index < 0:
            raise ToolError("frame index starts at 0.")
    summary = "Switch into the frame"
    if match is not None:
        summary += " %s" % _element_line(match)
    elif name:
        summary += " named \"%s\"" % name
    elif index not in (None, ""):
        summary += " at index %s" % index
    detail = _browser_detail(state)
    if selector:
        detail += "\nFrame selector (%s): %s" % (
            _selector_label(ai_tools, selector_type), selector)
    return dict(base, tool="browser_frame_action", kind="browser_control",
                summary=summary, detail=detail, arguments=arguments,
                frame_op="switch")


# -- dialogs --------------------------------------------------------------- #

def prepare_dialog(window, arguments, base, state):
    op = str(arguments.get("op") or "read").strip().lower()
    if op not in ("read", "wait", "accept", "dismiss"):
        raise ToolError(
            "browser_dialog needs op to be read, wait, accept, or dismiss.")
    if op in ("accept", "dismiss"):
        action = "Accept" if op == "accept" else "Dismiss"
        summary = "%s the page dialog" % action
        if op == "accept" and str(arguments.get("text") or "") != "":
            summary += " with text"
        return dict(base, tool="browser_dialog", kind="browser_write",
                    summary=summary, detail=_browser_detail(state),
                    arguments=arguments, dialog_op=op)
    summary = ("Wait for a page dialog" if op == "wait"
               else "Read the page dialog")
    return dict(base, tool="browser_dialog", kind="browser_read",
                summary=summary, arguments=arguments, dialog_op=op)


# -- screenshot ------------------------------------------------------------ #

def prepare_screenshot(window, arguments, base, state, ai_tools):
    region = str(arguments.get("region") or "visible").strip().lower()
    if region not in ("visible", "full", "full_page", "full-page", "page",
                      "document"):
        raise ToolError(
            "browser_screenshot region must be visible or full.")
    selector = str(arguments.get("selector") or "").strip()
    selector_type = str(arguments.get("selector_type") or "css")
    detail = _browser_detail(state)
    if selector:
        selector, match = _selector_match(
            window, ai_tools, base, selector, selector_type, "screenshot")
        detail += "\nElement (%s): %s" % (
            _selector_label(ai_tools, selector_type), selector)
        detail += "\nElement: %s" % _element_line(match)
    return dict(base, tool="browser_screenshot", kind="browser_read",
                summary=("Capture the full page" if region != "visible"
                         else "Capture the visible page"),
                detail=detail, arguments=arguments, screenshot=True)


# -- downloads ------------------------------------------------------------- #

def prepare_download(window, arguments, base, state):
    op = str(arguments.get("op") or "list").strip().lower()
    if op not in ("list", "wait"):
        raise ToolError("browser_download needs op to be list or wait.")
    if op == "wait":
        summary = "Wait for a browser download"
    else:
        summary = "List browser downloads"
    return dict(base, tool="browser_download", kind="browser_read",
                summary=summary, arguments=arguments, download_op=op)


# -- browser_action extras ------------------------------------------------- #

EVALUATE_SCRIPT_LIMIT = 20000


def prepare_evaluate_action(window, arguments, base, state):
    script = arguments.get("script")
    if not isinstance(script, str) or not script.strip():
        raise ToolError(
            "browser_action with op=\"evaluate\" needs a script.")
    if len(script) > EVALUATE_SCRIPT_LIMIT:
        raise ToolError(
            "The JavaScript is longer than %d characters."
            % EVALUATE_SCRIPT_LIMIT)
    action = {"op": "evaluate", "script": script}
    if arguments.get("timeout") not in (None, ""):
        try:
            action["timeout"] = float(arguments.get("timeout"))
        except (TypeError, ValueError):
            raise ToolError("The JavaScript timeout must be a number.")
    detail = _browser_detail(state)
    preview = script.strip().replace("\r", "\\r").replace("\n", "\\n")
    if len(preview) > 300:
        preview = preview[:300] + "…"
    detail += "\nScript: %s" % preview
    return dict(base, tool="browser_action", kind="browser_write",
                summary="Run JavaScript on the page", detail=detail,
                warning=("Arbitrary page code can change or navigate the "
                         "page, so review it before allowing it."),
                arguments=arguments, action=action)


def prepare_drag_action(window, arguments, base, state, ai_tools, match):
    target_selector = str(arguments.get("target_selector") or "").strip()
    target_type = str(arguments.get("target_selector_type") or "css")
    target_selector, target_match = _selector_match(
        window, ai_tools, base, target_selector, target_type, "drop target")
    action = {
        "op": "drag",
        "selector": str(arguments.get("selector") or ""),
        "selector_type": str(arguments.get("selector_type") or "css"),
        "target_selector": target_selector,
        "target_selector_type": target_type,
    }
    detail = _browser_detail(state)
    detail += "\nDrag: %s" % _element_line(match)
    detail += "\nDrop on (%s): %s\nElement: %s" % (
        _selector_label(ai_tools, target_type), target_selector,
        _element_line(target_match))
    return dict(base, tool="browser_action", kind="browser_write",
                summary="Drag %s onto %s"
                        % (_element_line(match), _element_line(target_match)),
                detail=detail,
                warning="The page may change after the drop.",
                arguments=arguments, action=action)


def prepare_modifiers(arguments):
    raw = arguments.get("modifiers")
    if raw is None or raw == "":
        return []
    if isinstance(raw, str):
        raw = [part for part in raw.replace(",", "+").split("+") if part]
    if not isinstance(raw, list):
        raise ToolError("modifiers must be an array such as [\"ctrl\"].")
    names = []
    for item in raw:
        name = str(item or "").strip().lower()
        if not name:
            continue
        if name not in ("ctrl", "control", "shift", "alt", "option", "meta",
                        "cmd", "command", "super", "win"):
            raise ToolError(
                "modifiers support ctrl, shift, alt, and meta, not \"%s\"."
                % item)
        canonical = {
            "control": "ctrl", "option": "alt", "cmd": "meta",
            "command": "meta", "super": "meta", "win": "meta",
        }.get(name, name)
        if canonical not in names:
            names.append(canonical)
    return names


# -- execution ------------------------------------------------------------- #

def execute_frame(window, prepared):
    arguments = prepared.get("arguments") or {}
    result = _browser_module().frame_action(window, arguments, prepared)
    return _browser_result(result, prepared.get("tab_id"))


def execute_dialog(window, prepared):
    arguments = prepared.get("arguments") or {}
    result = _browser_module().handle_dialog(window, arguments, prepared)
    return _browser_result(result, prepared.get("tab_id"))


def execute_screenshot(window, prepared):
    arguments = prepared.get("arguments") or {}
    result = _browser_module().screenshot(window, arguments, prepared)
    return _browser_result(result, prepared.get("tab_id"))


def execute_download(window, prepared):
    arguments = prepared.get("arguments") or {}
    ai_tools = _browser_module()
    op = str(prepared.get("download_op") or "list")
    if op == "wait":
        result = ai_tools.wait_for_download(window, arguments)
    else:
        result = ai_tools.list_downloads(window)
    return _browser_result(result, prepared.get("tab_id"))


def _browser_module():
    from webstudio.browser.ai import interface
    return interface


def _browser_result(result, anchor):
    from webstudio.ai.agent.tools.browser import _browser_anchor_result
    return _browser_anchor_result(result, anchor)
