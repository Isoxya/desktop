# -*- coding: utf-8 -*-
"""JavaScript alert/confirm/prompt dialog brokering."""

import time
import weakref

from gi.repository import GLib

from webstudio.browser.builtin.common import (
    AI_DIALOG_MAX_HOLD_MS, ALERT_TTL_S, DIALOG_GRACE_MS, DIALOG_MAX_HOLD_MS,
    WebDriverException, WebKit,
)


class _DialogRecord(object):
    __slots__ = ("view", "dtype", "message", "default_text", "dialog",
                 "answered", "typed_text", "created", "expires")

    def __init__(self, view, dtype, message, default_text, dialog):
        self.view = view
        self.dtype = dtype
        self.message = message
        self.default_text = default_text
        self.dialog = dialog
        self.answered = False
        self.typed_text = None
        self.created = time.monotonic()
        self.expires = None

class DialogBroker(object):
    """Keeps page dialogs open so automations can read and answer them.

    While an automation runs, ``script-dialog`` is held (the page blocks until
    we resolve it) so ``switch_to.alert`` can see it.  Unanswered dialogs are
    auto-accepted after a short grace period so a page can never stay stuck;
    answered ones stay visible briefly so a later "Accept Alert" action still
    behaves like it would in a real browser.
    """

    def __init__(self, window):
        self.window = window
        self.pending = []
        self.recent = []
        self._hooked = weakref.WeakSet()

    def _log(self, msg):
        try:
            print(msg)
        except Exception:
            pass

    # -- wiring ----------------------------------------------------------- #
    def hook(self, view):
        if view in self._hooked:
            return
        try:
            view.connect("script-dialog", self._on_script_dialog)
        except Exception:
            return
        try:
            self._hooked.add(view)
        except TypeError:
            pass

    def _on_script_dialog(self, view, dialog):
        # Outside a run the page gets WebKit's own dialog (normal browsing).
        # The AI arms this broker only while one of its browser tools runs.
        if not (getattr(self.window, "is_running", False)
                or getattr(self.window, "_ws_ai_dialog_active", False)):
            return False
        try:
            dtype = dialog.get_dialog_type()
            if dtype == WebKit.ScriptDialogType.BEFORE_UNLOAD_CONFIRM:
                # Never block navigation: always proceed during an automation.
                dialog.confirm_set_confirmed(True)
                dialog.close()
                return True
            message = dialog.get_message() or ""
            default_text = ""
            if dtype == WebKit.ScriptDialogType.PROMPT:
                try:
                    # WebKit 6.0 name first; get_default_prompt() is the legacy one.
                    if hasattr(dialog, "prompt_get_default_text"):
                        default_text = dialog.prompt_get_default_text() or ""
                    else:
                        default_text = dialog.get_default_prompt() or ""
                except Exception:
                    pass
            rec = _DialogRecord(view, dtype, message, default_text, dialog)
            self.pending.append(rec)
            GLib.timeout_add(DIALOG_GRACE_MS, self._grace_tick, rec)
            return True
        except Exception:
            # Fail open so the page is never left frozen by our own bug.
            return False

    # -- policy ----------------------------------------------------------- #
    def _grace_tick(self, rec):
        if rec.answered:
            self._prune()
            return GLib.SOURCE_REMOVE
        ai_active = bool(getattr(self.window, "_ws_ai_dialog_active", False))
        running = bool(getattr(self.window, "is_running", False)) or ai_active
        stopped = bool(getattr(self.window, "stop_requested", False))
        held_ms = (time.monotonic() - rec.created) * 1000.0
        limit = AI_DIALOG_MAX_HOLD_MS if ai_active else DIALOG_MAX_HOLD_MS
        # Keep holding while an automation or the AI may still answer it (the
        # worker thread runs idle callbacks while a page script waits on the
        # dialog, so "Accept Alert" can land mid-click).  Only let go when the
        # run ended, Stop was pressed, or the dialog was never handled for too
        # long.  A held dialog keeps the whole page script blocked.
        if not running or stopped or held_ms >= limit:
            if ai_active and not getattr(self.window, "is_running", False):
                try:
                    self.window._ws_ai_dialog_active = False
                except Exception:
                    pass
            self.resolve(rec, accept=True)
        else:
            GLib.timeout_add(DIALOG_GRACE_MS, self._grace_tick, rec)
        return GLib.SOURCE_REMOVE

    def open_record(self):
        """The dialog that is still waiting for an answer, if any."""
        for rec in self.pending:
            if not rec.answered:
                return rec
        return None

    def resolve(self, rec, accept=True):
        if rec.answered:
            return
        rec.answered = True
        dlg = rec.dialog
        try:
            if rec.dtype == WebKit.ScriptDialogType.PROMPT:
                if accept:
                    # The dialog's text is NULL until we write it, so accept()
                    # must set the typed text or the prompt's default.
                    text = rec.typed_text if rec.typed_text is not None else (rec.default_text or "")
                    dlg.prompt_set_text(text)
                # Dismiss: leave the text untouched (NULL) so prompt() yields
                # null in the page, matching WebDriver's dismiss semantics.
                # (prompt_set_text(NULL) is rejected by the introspection.)
            elif rec.dtype == WebKit.ScriptDialogType.CONFIRM:
                dlg.confirm_set_confirmed(bool(accept))
        except Exception as err:
            # Never leave the page blocked: close() below still runs and the
            # failure is reported in the log.
            self._log("Could not configure JavaScript dialog answer: %s" % err)
        finally:
            # close() tells WebKit we are done; without it the page script
            # stays blocked on alert()/confirm()/prompt() forever.
            try:
                dlg.close()
            except Exception as err:
                self._log("Could not close JavaScript dialog: %s" % err)
        if rec in self.pending:
            self.pending.remove(rec)
        rec.expires = time.monotonic() + ALERT_TTL_S
        self.recent.append(rec)
        self._prune()

    def resolve_all(self):
        for rec in list(self.pending):
            self.resolve(rec, accept=True)
        self.recent = []

    def reset(self):
        """Forget dialogs from a previous run when a new one starts."""
        self.resolve_all()

    def _prune(self):
        now = time.monotonic()
        self.recent = [r for r in self.recent if r.expires and now <= r.expires]

    def take_alert(self):
        """Return an alert object for the open (or just-answered) dialog."""
        self._prune()
        for rec in self.pending:
            if not rec.answered:
                return BuiltinAlert(self, rec)
        for rec in self.recent:
            if rec.expires and time.monotonic() <= rec.expires:
                return BuiltinAlert(self, rec)
        return None

    def take_open_alert(self):
        """Alert object for a dialog that still waits for an answer."""
        self._prune()
        for rec in self.pending:
            if not rec.answered:
                return BuiltinAlert(self, rec)
        return None

class BuiltinAlert(object):
    """``WebDriverWait(...).until(EC.alert_is_present())`` compatible alert."""

    def __init__(self, broker, rec):
        self._broker = broker
        self._rec = rec

    @property
    def text(self):
        return self._rec.message

    def accept(self):
        self._broker.resolve(self._rec, accept=True)

    def dismiss(self):
        self._broker.resolve(self._rec, accept=False)

    def send_keys(self, value):
        if self._rec.dtype != (WebKit.ScriptDialogType.PROMPT if WebKit else None):
            raise WebDriverException("Only prompt dialogs accept typed text.")
        self._rec.typed_text = (self._rec.typed_text or "") + str(value)
