# -*- coding: utf-8 -*-
"""JavaScript dialog brokering for the WebView2 CDP driver.

WebView2 reports dialogs through ``Page.javascriptDialogOpening``.  The page
stays blocked until ``Page.handleJavaScriptDialog`` answers the dialog, which
is exactly the behaviour the action catalog expects from ``switch_to.alert``.
"""

import time

from gi.repository import GLib

from webstudio.browser.compat import NoAlertPresentException, WebDriverException


ALERT_TTL_S = 5.0
DIALOG_GRACE_MS = 700
DIALOG_MAX_HOLD_MS = 6000
AI_DIALOG_MAX_HOLD_MS = 45000


class _DialogRecord:
    __slots__ = (
        "host", "dtype", "message", "default_text", "answered", "typed_text",
        "created", "expires",
    )

    def __init__(self, host, dtype, message, default_text=""):
        self.host = host
        self.dtype = str(dtype or "alert")
        self.message = str(message or "")
        self.default_text = str(default_text or "")
        self.answered = False
        self.typed_text = None
        self.created = time.monotonic()
        self.expires = None


class WebView2DialogBroker:
    """Hold CDP dialogs open until an automation answers them."""

    def __init__(self, driver):
        self.driver = driver
        self.pending = []
        self.recent = []

    # -- CDP event callbacks ---------------------------------------------- #
    def hook(self, _host):
        """The driver installs the CDP subscriptions itself."""
        return None

    def opened(self, host, payload):
        payload = payload or {}
        dtype = str(payload.get("type") or "alert")
        message = str(payload.get("message") or "")
        default_text = str(payload.get("defaultPrompt") or "")
        if dtype == "beforeunload":
            # Never leave a navigation stuck on an unload prompt.
            self._send(host, True, None)
            return
        record = _DialogRecord(host, dtype, message, default_text)
        self.pending.append(record)
        GLib.timeout_add(DIALOG_GRACE_MS, self._grace_tick, record)

    def closed(self, _host, _payload):
        return None

    # -- policy ------------------------------------------------------------ #
    def _grace_tick(self, record):
        if record.answered:
            self._prune()
            return GLib.SOURCE_REMOVE
        window = getattr(self.driver, "window", None)
        ai_active = bool(getattr(window, "_ws_ai_dialog_active", False))
        running = bool(getattr(window, "is_running", False)) or ai_active
        stopped = bool(getattr(window, "stop_requested", False))
        held_ms = (time.monotonic() - record.created) * 1000.0
        limit = AI_DIALOG_MAX_HOLD_MS if ai_active else DIALOG_MAX_HOLD_MS
        if not running or stopped or held_ms >= limit:
            if ai_active and not getattr(window, "is_running", False):
                try:
                    window._ws_ai_dialog_active = False
                except Exception:
                    pass
            self.resolve(record, accept=True)
        else:
            GLib.timeout_add(DIALOG_GRACE_MS, self._grace_tick, record)
        return GLib.SOURCE_REMOVE

    def _send(self, host, accept, prompt_text):
        try:
            params = {"accept": bool(accept)}
            if prompt_text is not None:
                params["promptText"] = str(prompt_text)
            host.cdp.call("Page.handleJavaScriptDialog", params, timeout=10.0)
        except Exception as exc:
            print("Could not answer a JavaScript dialog: %s" % (exc,))

    def resolve(self, record, accept=True):
        if record.answered:
            return
        record.answered = True
        if record.dtype == "prompt" and accept:
            text = (
                record.typed_text
                if record.typed_text is not None
                else record.default_text
            )
        else:
            text = None
        self._send(record.host, accept, text)
        try:
            self.pending.remove(record)
        except ValueError:
            pass
        record.expires = time.monotonic() + ALERT_TTL_S
        self.recent.append(record)
        self._prune()

    def resolve_all(self):
        for record in list(self.pending):
            self.resolve(record, accept=True)
        self.recent = []

    def reset(self):
        self.resolve_all()

    def _prune(self):
        now = time.monotonic()
        self.recent = [
            record for record in self.recent
            if record.expires and now <= record.expires
        ]

    def take_alert(self):
        self._prune()
        for record in self.pending:
            if not record.answered:
                return WebView2Alert(self, record)
        for record in self.recent:
            if record.expires and time.monotonic() <= record.expires:
                return WebView2Alert(self, record)
        return None

    def take_open_alert(self):
        self._prune()
        for record in self.pending:
            if not record.answered:
                return WebView2Alert(self, record)
        return None


class WebView2Alert:
    """A WebDriver-shaped alert for one WebView2 dialog."""

    def __init__(self, broker, record):
        self._broker = broker
        self._record = record

    @property
    def text(self):
        if self._record is None:
            raise NoAlertPresentException("No alert is open.")
        return self._record.message

    def accept(self):
        if self._record is None:
            raise NoAlertPresentException("No alert is open.")
        self._broker.resolve(self._record, accept=True)

    def dismiss(self):
        if self._record is None:
            raise NoAlertPresentException("No alert is open.")
        self._broker.resolve(self._record, accept=False)

    def send_keys(self, value):
        if self._record is None:
            raise NoAlertPresentException("No alert is open.")
        if self._record.dtype != "prompt":
            raise WebDriverException("Only prompt dialogs accept typed text.")
        self._record.typed_text = (
            (self._record.typed_text or "") + str(value)
        )


__all__ = [
    "ALERT_TTL_S", "AI_DIALOG_MAX_HOLD_MS", "DIALOG_GRACE_MS",
    "DIALOG_MAX_HOLD_MS", "WebView2Alert", "WebView2DialogBroker",
]
