# -*- coding: utf-8 -*-
"""The one read-only browser tool.

``browser_read`` is an umbrella over the existing browser reader plumbing.  It
never clicks, types, opens a tab, accepts a dialog, or saves a download.  The
browser-control half of the old surface lives under ``run_command`` now.
"""

from isoxya.ai.agent.tools.browser import _execute_browser, _prepare_browser
from isoxya.ai.agent.tools.common import ToolError, _as_bool

_READ_OPS = (
    "dom", "text", "url", "wait", "tabs", "frames", "dialog",
    "downloads", "screenshot",
)


def _translated(arguments, internal, overrides=None):
    values = dict(arguments)
    values.pop("op", None)
    if overrides:
        values.update(overrides)
    return values


def _prepare_browser_read(window, arguments, browser_anchor=None):
    arguments = arguments if isinstance(arguments, dict) else {}
    op = str(arguments.get("op") or "").strip().lower()
    if op not in _READ_OPS:
        raise ToolError(
            "browser_read op must be one of: %s." % ", ".join(_READ_OPS))

    if op == "dom":
        internal = "browser_dom"
        translated = _translated(arguments, internal)
    elif op == "text":
        internal = "browser_visible"
        translated = _translated(arguments, internal)
    elif op == "url":
        internal = "browser_url"
        translated = _translated(arguments, internal)
    elif op == "wait":
        internal = "browser_wait"
        translated = _translated(arguments, internal)
    elif op == "tabs":
        internal = "browser_tabs"
        translated = _translated(arguments, internal)
    elif op == "frames":
        internal = "browser_frame_action"
        translated = _translated(arguments, internal, {"op": "list"})
    elif op == "dialog":
        internal = "browser_dialog"
        wait = _as_bool(arguments.get("wait"))
        translated = _translated(
            arguments, internal, {"op": "wait" if wait else "read"})
    elif op == "downloads":
        internal = "browser_download"
        wait = _as_bool(arguments.get("wait"))
        translated = _translated(
            arguments, internal, {"op": "wait" if wait else "list"})
    else:
        internal = "browser_screenshot"
        translated = _translated(arguments, internal)

    prepared = _prepare_browser(
        window, internal, translated, browser_anchor)
    if prepared.get("kind") == "browser_gate":
        prepared = dict(prepared)
        prepared["tool"] = "browser_read"
        prepared["arguments"] = arguments
        prepared["read_op"] = op
        return prepared
    prepared = dict(prepared)
    prepared["tool"] = "browser_read"
    prepared["browser_tool"] = internal
    prepared["browser_arguments"] = translated
    prepared["arguments"] = arguments
    prepared["read_op"] = op
    return prepared


def _execute_browser_read(window, prepared):
    internal = str(prepared.get("browser_tool") or "")
    if not internal:
        raise ToolError("The browser read was not prepared.")
    forwarded = dict(prepared)
    forwarded["tool"] = internal
    forwarded["arguments"] = prepared.get("browser_arguments") or {}
    return _execute_browser(window, forwarded)
