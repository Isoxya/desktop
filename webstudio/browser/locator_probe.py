# -*- coding: utf-8 -*-
"""Test a locator against the live page without running an action.

The action editor needs an answer to "does this selector match anything?"
without starting a browser, navigating, or mutating the page.  A run may have
a live driver attached, in which case its frame context and backend are used.
Otherwise the selected tab is probed directly with the same page-side helpers
the built-in driver uses.
"""

import json
import re
import time

PROBE_TIMEOUT = 5.0


class LocatorProbeError(RuntimeError):
    """A locator test that could not be completed on the live page."""


def _normalize_text(value, limit=1000):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if limit and len(text) > limit:
        text = text[:max(0, limit - 3)].rstrip() + "..."
    return text


def _clip(value, limit):
    text = _normalize_text(value)
    if len(text) <= limit:
        return text
    return text[:max(0, limit - 3)].rstrip() + "..."


def _backend_label(driver=None):
    return "Built-in browser"


def _format_error(exc, driver=None):
    message = str(exc).strip() or type(exc).__name__
    return f"{_backend_label(driver)}: {type(exc).__name__}: {message}"


def _result(count, tag="", text="", visible=False):
    return {
        "count": max(0, int(count)),
        "tag": str(tag or "").strip().lower(),
        "text": _normalize_text(text),
        "visible": bool(visible),
    }


def _probe_with_driver(driver, strategy, value):
    from webstudio.browser.locators import locator_for

    by, selector = locator_for(strategy, value)
    try:
        elements = list(driver.find_elements(by, selector))
    except Exception as exc:
        raise LocatorProbeError(_format_error(exc, driver)) from exc

    if not elements:
        return _result(0)
    first = elements[0]
    try:
        text = first.text
    except Exception as exc:
        raise LocatorProbeError(_format_error(exc, driver)) from exc
    try:
        visible = bool(first.is_displayed())
    except Exception as exc:
        raise LocatorProbeError(_format_error(exc, driver)) from exc
    try:
        tag = first.tag_name
    except Exception:
        tag = ""
    return _result(len(elements), tag, text, visible)


def _selected_view(parent):
    tab_view = getattr(parent, "browser_tab_view", None)
    if tab_view is not None:
        try:
            page = tab_view.get_selected_page()
        except Exception:
            page = None
        if page is not None:
            try:
                child = page.get_child()
            except Exception:
                child = None
            if child is not None and hasattr(child, "evaluate_javascript"):
                return child
    view = getattr(parent, "web_view", None)
    if view is not None and hasattr(view, "evaluate_javascript"):
        return view
    return None


def _await_javascript(parent, view, script, timeout=PROBE_TIMEOUT):
    # Import through the built-in browser package so this module stays out of
    # the domain layer's direct GTK import boundary.
    from webstudio.browser.builtin.common import GLib

    state = {}
    previous = getattr(parent, "_ws_eval_view", None)
    if parent is not None:
        parent._ws_eval_view = view

    def callback(source, result, data=None):
        try:
            state["value"] = view.evaluate_javascript_finish(result)
        except Exception as exc:
            state["error"] = exc

    try:
        view.evaluate_javascript(
            script, -1, None, None, None, callback, None)
        context = GLib.MainContext.default()
        deadline = time.monotonic() + float(timeout)
        while "value" not in state and "error" not in state:
            if time.monotonic() > deadline:
                raise LocatorProbeError(
                    "The built-in browser took too long to test the locator.")
            if context.pending():
                context.iteration(False)
            else:
                time.sleep(0.002)
    finally:
        if parent is not None:
            parent._ws_eval_view = previous

    if "error" in state:
        exc = state["error"]
        message = getattr(exc, "message", None) or str(exc)
        raise LocatorProbeError(
            f"Built-in browser: {type(exc).__name__}: {message}")
    return state.get("value")


def _probe_with_view(parent, view, strategy, value, timeout=PROBE_TIMEOUT):
    from webstudio.browser.builtin.script import (
        _decode, _wrap, javascript_to_python,
    )
    from webstudio.browser.locators import locator_for

    by, selector = locator_for(strategy, value)
    body = (
        "var scope = wsCtx([]).doc;\n"
        "var list = wsAll(scope, scope, %s, %s);\n"
        "var first = list.length ? list[0] : null;\n"
        "return {ok: {count: list.length, "
        "tag: first ? String(first.tagName || '').toLowerCase() : '', "
        "text: first ? wsText(first) : '', "
        "visible: first ? wsVisible(first) : false}};"
    ) % (json.dumps(str(by)), json.dumps(str(selector)))
    try:
        raw = _await_javascript(parent, view, _wrap(body), timeout=timeout)
        data = _decode(javascript_to_python(raw))
    except LocatorProbeError:
        raise
    except Exception as exc:
        raise LocatorProbeError(_format_error(exc)) from exc
    if not isinstance(data, dict):
        raise LocatorProbeError(
            "Built-in browser: the page returned an unexpected locator result.")
    return _result(data.get("count", 0), data.get("tag", ""),
                   data.get("text", ""), data.get("visible", False))


def probe_locator(parent, strategy, value, timeout=PROBE_TIMEOUT):
    """Return match details for ``value`` on the active page.

    The page is only read.  No tab is created, no URL is loaded, and no driver
    is attached when one is not already present.  ``timeout`` bounds the
    built-in browser round-trip; the recorder uses a short one so a slow page
    cannot hold the event handler.
    """
    text = str(value or "").strip()
    if not text:
        raise LocatorProbeError("Enter a locator value to test.")

    driver = getattr(parent, "active_driver", None)
    if driver is not None:
        return _probe_with_driver(driver, strategy, text)

    view = _selected_view(parent)
    if view is None:
        raise LocatorProbeError(
            "No browser page is open. Open the Browser panel and load a page, "
            "then test the locator again.")
    return _probe_with_view(parent, view, strategy, text, timeout=timeout)


def describe_probe(result):
    """A short title and detail line for a probe result."""
    result = result if isinstance(result, dict) else {}
    count = max(0, int(result.get("count") or 0))
    if count == 0:
        return (
            "No matches",
            "No elements on the current page match this selector. Check the "
            "method and value; closed shadow roots cannot be searched.",
        )

    tag = str(result.get("tag") or "element")
    text = _clip(result.get("text"), 160)
    first = (f"First match: <{tag}> {text}" if text
             else f"First match: <{tag}> (no visible text)")
    visibility = "Visible" if result.get("visible") else "Not visible"
    if count == 1:
        return "1 match", f"{first} · {visibility}."
    return (
        f"{count} matches",
        f"{first} · {visibility}. The action uses the first match.",
    )


__all__ = [
    "LocatorProbeError", "PROBE_TIMEOUT", "describe_probe", "probe_locator",
]
