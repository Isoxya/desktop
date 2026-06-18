# -*- coding: utf-8 -*-
"""The GTK main-loop bridge used by the browser AI tools."""

import threading
import time

from gi.repository import GLib

from webstudio.browser.builtin import _decode, _wrap, javascript_to_python
from webstudio.browser.ai.common import BrowserToolError


def _on_main_thread():
    return threading.current_thread() is threading.main_thread()

def pump(seconds=0.1):
    """Let the GTK main loop run for a moment (main thread only)."""
    if not _on_main_thread():
        time.sleep(max(0.0, float(seconds)))
        return
    ctx = GLib.MainContext.default()
    deadline = time.monotonic() + max(0.0, float(seconds))
    while time.monotonic() < deadline:
        if ctx.pending():
            ctx.iteration(False)
        else:
            time.sleep(0.002)

def evaluate(view, body, timeout=12.0, label="the browser page"):
    """Run a wrapped JavaScript body in ``view`` and return its ``ok`` value.

    The AI tools execute on the GTK main thread, so a nested main-loop pump is
    safe here.  If a caller ever runs this from a worker thread, the script is
    scheduled on the main loop and the worker waits without touching GTK.
    """
    script = _wrap(body)
    state = {}
    done = threading.Event()

    def callback(source, result, data=None):
        try:
            state["value"] = view.evaluate_javascript_finish(result)
        except Exception as exc:  # pragma: no cover - WebKit failure path
            state["error"] = exc
        finally:
            done.set()

    def run():
        view.evaluate_javascript(script, -1, None, None, None, callback, None)

    if _on_main_thread():
        try:
            run()
        except Exception as exc:
            raise BrowserToolError(
                "Could not read %s: %s" % (label, exc))
        ctx = GLib.MainContext.default()
        deadline = time.monotonic() + float(timeout)
        while not done.is_set():
            if time.monotonic() > deadline:
                raise BrowserToolError(
                    "Timed out after %.0fs while reading %s."
                    % (float(timeout), label))
            if ctx.pending():
                ctx.iteration(False)
            else:
                time.sleep(0.002)
    else:  # pragma: no cover - the panel always calls on the main thread
        def schedule():
            try:
                run()
            except Exception as exc:
                state["error"] = exc
                done.set()
            return False

        GLib.idle_add(schedule)
        if not done.wait(float(timeout)):
            raise BrowserToolError(
                "Timed out after %.0fs while reading %s."
                % (float(timeout), label))

    if "error" in state:
        raise BrowserToolError(
            "Could not read %s: %s" % (label, state["error"]))
    try:
        return _decode(javascript_to_python(state.get("value")))
    except BrowserToolError:
        raise
    except Exception as exc:
        raise BrowserToolError(
            "The page refused the request: %s" % (str(exc).strip() or exc))
