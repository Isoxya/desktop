# -*- coding: utf-8 -*-
"""Reading and answering JavaScript dialogs while the AI browses."""

import time

from isoxya.ai.browser.bridge import pump
from isoxya.ai.browser.common import BrowserToolError, _assert_prepared_target
from isoxya.ai.browser.target import selected_target
from isoxya.app.logging import get_logger
from isoxya.browser.builtin.common import WebKit
from isoxya.browser.builtin.dialogs import DialogBroker
from isoxya.browser.cdp.dialogs import CdpDialogBroker

LOG = get_logger("ai.browser.dialog")


class _WindowDriverAdapter:
    """The small driver surface the CDP dialog broker reads."""

    def __init__(self, window):
        self.window = window


class CdpAIDialogBroker(CdpDialogBroker):
    """A CDP dialog broker for AI browser tools.

    The automation driver installs its own subscriptions while a run is
    active.  AI tools use this variant when they own the page instead.
    """

    def __init__(self, window):
        super().__init__(_WindowDriverAdapter(window))
        self.window = window
        self.subscriptions = {}

    def hook(self, view):
        key = id(view)
        try:
            cdp = view.cdp
        except Exception as exc:
            LOG.warning("Could not watch CDP dialogs: %s", exc)
            return
        existing = self.subscriptions.get(key)
        if existing is not None:
            old_cdp, old_subscriptions = existing
            if old_cdp is cdp:
                return
            # Moving the browser panel between windows replaces the native
            # controller and its CDP client.  Drop the old subscriptions so
            # this broker watches the replacement controller too.
            for subscription in old_subscriptions:
                try:
                    subscription.close()
                except Exception:
                    pass
            self.subscriptions.pop(key, None)
        try:
            try:
                cdp.call("Page.enable")
            except Exception:
                pass
            subscriptions = [
                cdp.subscribe(
                    "Page.javascriptDialogOpening",
                    lambda payload, h=view: self.opened(h, payload)),
                cdp.subscribe(
                    "Page.javascriptDialogClosed",
                    lambda payload, h=view: self.closed(h, payload)),
            ]
        except Exception as exc:
            LOG.warning("Could not watch CDP dialogs: %s", exc)
            return
        self.subscriptions[key] = (cdp, subscriptions)

    def open_record(self):
        for record in self.pending:
            if not record.answered:
                return record
        return None


def _dialog_types():
    if WebKit is None:
        return {}, {}
    try:
        kinds = WebKit.ScriptDialogType
    except Exception:
        return {}, {}
    by_value = {
        getattr(kinds, "ALERT", None): "alert",
        getattr(kinds, "CONFIRM", None): "confirm",
        getattr(kinds, "PROMPT", None): "prompt",
        getattr(kinds, "BEFORE_UNLOAD_CONFIRM", None): "beforeunload",
    }
    by_name = {
        "alert": getattr(kinds, "ALERT", None),
        "confirm": getattr(kinds, "CONFIRM", None),
        "prompt": getattr(kinds, "PROMPT", None),
        "beforeunload": getattr(kinds, "BEFORE_UNLOAD_CONFIRM", None),
    }
    return by_value, by_name


def dialog_type(record):
    """A stable name for one dialog record."""
    kind = getattr(record, "dtype", None)
    if isinstance(kind, str):
        return kind.strip().lower() or "dialog"
    by_value, _by_name = _dialog_types()
    return by_value.get(kind, "dialog")


def describe_record(record):
    if record is None:
        return {"open": False}
    return {
        "open": True,
        "type": dialog_type(record),
        "message": str(getattr(record, "message", "") or ""),
        "default_text": str(getattr(record, "default_text", "") or ""),
        "answered": bool(getattr(record, "answered", False)),
    }


def _current_view(window):
    view = getattr(window, "web_view", None)
    if view is not None:
        return view
    tab_view = getattr(window, "browser_tab_view", None)
    if tab_view is None:
        return None
    try:
        page = tab_view.get_selected_page()
        return page.get_child() if page is not None else None
    except Exception:
        return None


def broker_for(window, view=None):
    """The window's dialog broker, shared with a running automation."""
    broker = getattr(window, "_ws_dialog_broker", None)
    if broker is not None:
        return broker
    view = view or _current_view(window)
    if getattr(view, "IS_CDP", False):
        broker = CdpAIDialogBroker(window)
    else:
        broker = DialogBroker(window)
    try:
        window._ws_dialog_broker = broker
    except Exception:
        pass
    return broker


def arm(window, view):
    """Intercept dialogs while one AI action runs."""
    broker = broker_for(window, view)
    broker.hook(view)
    try:
        view._ws_ai_dialog_broker = broker
    except Exception:
        pass
    try:
        window._ws_ai_dialog_active = True
    except Exception:
        pass
    return broker


def disarm(window):
    """Stop intercepting new dialogs, unless one is still waiting."""
    broker = getattr(window, "_ws_dialog_broker", None)
    pending = None
    if broker is not None:
        try:
            pending = broker.open_record()
        except Exception:
            pending = None
    try:
        window._ws_ai_dialog_active = False
    except Exception:
        pass
    if pending is not None:
        # The page is still blocked; keep the active flag so the broker holds
        # the dialog until the AI answers it or the safety timeout expires.
        try:
            window._ws_ai_dialog_active = True
        except Exception:
            pass
    return pending


def pending(window):
    broker = getattr(window, "_ws_dialog_broker", None)
    if broker is None:
        return None
    try:
        return broker.open_record()
    except Exception:
        return None


def dialog_status(window):
    record = pending(window)
    if record is not None:
        return describe_record(record)
    broker = getattr(window, "_ws_dialog_broker", None)
    if broker is not None:
        try:
            alert = broker.take_alert()
        except Exception:
            alert = None
        if alert is not None:
            record = getattr(alert, "_rec", None)
            if record is None:
                record = getattr(alert, "_record", None)
            return describe_record(record)
    return {"open": False}


def _resolve(window, record, accept, text):
    if record is None:
        raise BrowserToolError("There is no JavaScript dialog to answer.")
    if text is not None and dialog_type(record) == "prompt":
        record.typed_text = str(text)
    broker = broker_for(window)
    try:
        broker.resolve(record, accept=accept)
    except Exception as exc:
        raise BrowserToolError(
            "The dialog could not be answered: %s" % (str(exc).strip() or exc))
    if pending(window) is None:
        try:
            window._ws_ai_dialog_active = False
        except Exception:
            pass
    return describe_record(record)


def handle_dialog(window, arguments, prepared=None):
    """Read, wait for, accept, or dismiss the page's current dialog."""
    if prepared is not None:
        _assert_prepared_target(selected_target(window), prepared)
    op = str(arguments.get("op") or "read").strip().lower()
    if op not in ("read", "wait", "accept", "dismiss"):
        raise BrowserToolError(
            "browser_dialog needs op to be read, wait, accept, or dismiss.")
    if op == "read":
        return dialog_status(window)

    if op == "wait":
        try:
            timeout = float(arguments.get("timeout", 10))
        except (TypeError, ValueError):
            timeout = 10.0
        timeout = max(0.1, min(60.0, timeout))
        record = pending(window)
        if record is None:
            target = selected_target(window)
            arm(window, target.view)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                record = pending(window)
                if record is not None:
                    break
                pump(0.1)
            if record is None:
                disarm(window)
                return {"open": False, "timed_out": True,
                        "waited_seconds": round(timeout, 2)}
        return describe_record(record)

    record = pending(window)
    if record is None:
        return {"open": False, "answered": False}
    text = arguments.get("text")
    result = _resolve(window, record, op == "accept", text)
    result["answered"] = True
    result["accepted"] = op == "accept"
    return result
