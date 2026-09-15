# -*- coding: utf-8 -*-
"""Waiting for a page to reach a state the next action needs."""

import json
import time

from webstudio.browser.ai.bridge import evaluate, pump
from webstudio.browser.ai.common import (
    BrowserToolError, _assert_prepared_target,
)
from webstudio.browser.ai.page import _AI_HELPERS, _selector_by
from webstudio.browser.ai.target import (
    _page_loading, _page_title, _page_url, frame_path, page_state,
    selected_target, target_state,
)
from webstudio.browser.ai.wait_conditions import (
    WAIT_CONDITIONS, WAIT_STATES, selector_matches,
)


def _selector_wait_body(spec):
    args = {
        "by": _selector_by(spec.get("selector_type")),
        "sel": str(spec.get("selector") or ""),
        "max_matches": 5,
    }
    return (
        _AI_HELPERS
        + "\nvar A = " + json.dumps(args) + ";\n"
        + "var els = wsAll(document, document, A.by, A.sel);\n"
        + "var visible = 0, clickable = 0, matches = [];\n"
        + "for (var i = 0; i < els.length; i++) {\n"
        + "    if (wsVisible(els[i])) {\n"
        + "        visible++;\n"
        + "        if (wsEnabled(els[i])) clickable++;\n"
        + "    }\n"
        + "    if (i < A.max_matches) matches.push(wsDescribe(els[i], true));\n"
        + "}\n"
        + "return {ok: {match_count: els.length, visible_count: visible,\n"
        + "             clickable_count: clickable, matches: matches,\n"
        + "             selector: A.sel, selector_type: A.by}};\n"
    )


def _fatal_wait_error(error):
    """An invalid selector will not start working by waiting."""
    text = str(error or "").lower()
    return ("invalid css selector" in text
            or "invalid xpath" in text
            or "unsupported locator" in text)


def _check(target, spec):
    """Return ``(matched, detail)`` for one polling round."""
    condition = str(spec.get("condition") or "")
    if condition == "ready_state":
        wanted = str(spec.get("value") or "complete")
        result = evaluate(
            target.view,
            "return {ok: {ready_state: String(document.readyState || '')}};",
            timeout=4.0,
            label="the page ready state",
            frame_path=frame_path(target))
        ready = str((result or {}).get("ready_state") or "")
        return ready == wanted, {"ready_state": ready, "expected": wanted}
    if condition == "not_loading":
        loading = _page_loading(target.view)
        result = evaluate(
            target.view,
            "return {ok: {ready_state: String(document.readyState || '')}};",
            timeout=4.0,
            label="the page ready state",
            frame_path=frame_path(target))
        ready = str((result or {}).get("ready_state") or "")
        return (not loading and ready == "complete"), {
            "loading": loading, "ready_state": ready}
    if condition == "selector":
        result = evaluate(
            target.view, _selector_wait_body(spec), timeout=8.0,
            label="the selector", frame_path=frame_path(target))
        result = result if isinstance(result, dict) else {}
        return selector_matches(spec, result), result
    if condition == "text":
        wanted = str(spec.get("text") or "")
        args = {"text": wanted}
        result = evaluate(
            target.view,
            "var A = " + json.dumps(args) + ";\n"
            "var text = String(document.body ? document.body.innerText : '');\n"
            "return {ok: {found: text.indexOf(A.text) >= 0,\n"
            "             text_length: text.length}};",
            timeout=5.0,
            label="the visible text",
            frame_path=frame_path(target))
        result = result if isinstance(result, dict) else {}
        found = bool(result.get("found"))
        return found, {
            "found": found,
            "text_length": int(result.get("text_length") or 0),
        }
    if condition == "url_contains":
        wanted = str(spec.get("text") or "")
        url = _page_url(target.view)
        return wanted in url, {"url": url, "expected": wanted}
    if condition == "title_contains":
        wanted = str(spec.get("text") or "")
        title = _page_title(target.page, target.view)
        return wanted in title, {"title": title, "expected": wanted}
    raise BrowserToolError('Unknown wait condition "%s".' % condition)


def wait_for(window, spec, prepared=None):
    """Poll the visible tab until a condition matches or the timeout expires.

    The main loop is pumped between checks, so the window stays responsive and
    the user can still switch tabs.  A tab change stops the wait instead of
    letting it observe a different page.
    """
    target = selected_target(window)
    _assert_prepared_target(target, prepared)
    condition = str(spec.get("condition") or "").strip().lower()
    if condition not in WAIT_CONDITIONS:
        raise BrowserToolError(
            "condition must be one of: %s." % ", ".join(WAIT_CONDITIONS))
    if condition == "selector":
        state = str(spec.get("state") or "visible").strip().lower()
        if state not in WAIT_STATES:
            raise BrowserToolError(
                "state must be one of: %s." % ", ".join(WAIT_STATES))
    try:
        timeout = float(spec.get("timeout", 10.0))
    except (TypeError, ValueError):
        timeout = 10.0
    timeout = max(0.1, min(60.0, timeout))
    try:
        seconds = float(spec.get("seconds", 1.0))
    except (TypeError, ValueError):
        seconds = 1.0
    seconds = max(0.0, min(60.0, seconds))
    interval = 0.2
    started = time.monotonic()
    deadline = started + (seconds if condition == "time" else timeout)
    detail = {}
    matched = False
    error = ""

    while True:
        if condition == "time":
            pump(seconds)
            current = selected_target(window)
            if current.tab_id != target.tab_id:
                raise BrowserToolError(
                    "The visible browser tab changed while waiting, so the "
                    "wait was stopped. Read the tabs again.")
            matched = True
            detail = {"seconds": seconds}
            break
        current = selected_target(window)
        if current.tab_id != target.tab_id:
            raise BrowserToolError(
                "The visible browser tab changed while waiting, so the wait "
                "was stopped. Read the tabs again.")
        try:
            matched, detail = _check(target, spec)
        except BrowserToolError as exc:
            if _fatal_wait_error(exc):
                raise
            error = str(exc)
            matched = False
            detail = {"error": error}
        if matched:
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        pump(min(interval, remaining))

    waited = time.monotonic() - started
    result = {
        "condition": condition,
        "matched": bool(matched),
        "timed_out": bool(not matched and condition != "time"),
        "waited_seconds": round(waited, 2),
        "timeout": None if condition == "time" else round(timeout, 2),
        "detail": detail,
        "tab": target_state(target),
        "page": page_state(target),
    }
    if error:
        result["error"] = error
    return result
