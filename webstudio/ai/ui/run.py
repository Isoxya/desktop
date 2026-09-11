# -*- coding: utf-8 -*-
"""One agent run: state, queued messages and checkpoints."""

import threading
import time

from gi.repository import Gtk, GLib
from webstudio.ai.checkpoint import checkpoint_due, checkpoint_mode
from webstudio.secrets import redact_text, redact_value





class AIRunMixin:
    """Tracks the current run and its saved checkpoint."""

    def _ai_now(self):
        """The time of the day, as a short stamp beside a message."""
        return time.strftime("%H:%M")

    def _ai_run_stamp(self):
        return time.strftime("%Y-%m-%d %H:%M:%S")

    def _ai_has_active_run(self):
        run = getattr(self, "ai_run", None)
        return bool(isinstance(run, dict) and run.get("active")
                    and not run.get("cancelled"))

    def _ai_pending_user_guard(self):
        """The lock that protects the messages waiting for the model."""
        lock = getattr(self, "_ai_pending_user_lock", None)
        if lock is None:
            lock = threading.Lock()
            self._ai_pending_user_lock = lock
            if not hasattr(self, "_ai_pending_user_messages"):
                self._ai_pending_user_messages = []
        return lock

    def _ai_queue_user_message(self, message):
        """Hold a message until the running model can see it."""
        with self._ai_pending_user_guard():
            self._ai_pending_user_messages.append(message)

    def _ai_has_pending_user_messages(self):
        with self._ai_pending_user_guard():
            return bool(self._ai_pending_user_messages)

    def _ai_take_pending_user_messages(self):
        """Remove and return the messages waiting for the next model call."""
        with self._ai_pending_user_guard():
            pending = list(self._ai_pending_user_messages)
            self._ai_pending_user_messages.clear()
            return pending

    def _ai_clear_pending_user_messages(self):
        with self._ai_pending_user_guard():
            self._ai_pending_user_messages.clear()

    def _ai_set_run_status(self, status, error=None):
        run = getattr(self, "ai_run", None)
        if not isinstance(run, dict):
            return
        run["status"] = str(status or "model")
        run["updated_at"] = self._ai_run_stamp()
        if error is not None:
            run["last_error"] = str(error or "")
        elif run.get("status") != "interrupted":
            run.pop("last_error", None)

    def _ai_begin_run(self, run_id, status="model"):
        previous = getattr(self, "ai_run", None)
        started = None
        if isinstance(previous, dict):
            started = previous.get("started_at")
        self.ai_run = {
            "active": True,
            "cancelled": False,
            "status": status,
            "run_id": str(run_id),
            "started_at": started or self._ai_run_stamp(),
            "updated_at": self._ai_run_stamp(),
            "retries": 0,
        }

    def _ai_checkpoint(self, force=False, blocking=False):
        """Write the conversation and the unfinished run to the project.

        Streamed text is checkpointed at most once a second so a crash loses
        no more than the last moment of an answer, without rewriting the
        project for every token.  Ordinary checkpoints share the edit save
        debounce, and forced checkpoints snapshot on the main thread but do
        the archive work on the save worker.  ``blocking`` is only for close,
        where the window may be destroyed before a worker finishes.
        """
        run = getattr(self, "ai_run", None)
        if isinstance(run, dict):
            run["updated_at"] = self._ai_run_stamp()
        now = time.monotonic()
        last = getattr(self, "_ai_last_checkpoint", 0.0)
        if not checkpoint_due(force, now, last):
            return
        self._ai_last_checkpoint = now
        request_save = getattr(self, "request_save", None)
        start_background = getattr(self, "_start_background_save", None)
        mode = checkpoint_mode(
            force, blocking, callable(request_save), callable(start_background))
        try:
            if mode == "debounced":
                request_save("ai checkpoint")
            elif mode == "background":
                start_background()
            else:
                self.save_ai_chat()
        except Exception as exc:
            print(f"Could not save the AI checkpoint: {exc}")

    def _ai_new_message_id(self):
        sequence = getattr(self, "_ai_message_seq", 0) + 1
        self._ai_message_seq = sequence
        return f"msg_{int(time.time() * 1000)}_{sequence}"

    def _ai_new_tool_call_id(self, run_id=None):
        sequence = getattr(self, "_ai_tool_call_seq", 0) + 1
        self._ai_tool_call_seq = sequence
        return f"tool_{run_id or 'run'}_{sequence}"

    def _ai_mark_assistant_complete(self, run_id=None):
        wanted = str(run_id) if run_id is not None else None
        for entry in getattr(self, "ai_chat", []) or []:
            if str(entry.get("role") or "") != "assistant":
                continue
            if not entry.get("incomplete"):
                continue
            if wanted is not None and str(entry.get("run_id") or "") != wanted:
                continue
            entry["incomplete"] = False

    def _ai_pending_tool_messages(self):
        return [
            entry for entry in (getattr(self, "ai_chat", None) or [])
            if (str(entry.get("role") or "") == "tool"
                and str(entry.get("status") or "").lower()
                in ("pending", "awaiting_approval", "awaiting_answer",
                    "running"))
        ]

    def _ai_pending_tool_message(self, call_id):
        if not call_id:
            return None
        for entry in reversed(getattr(self, "ai_chat", None) or []):
            if (str(entry.get("role") or "") == "tool"
                    and str(entry.get("id") or "") == str(call_id)
                    and str(entry.get("status") or "").lower()
                    in ("pending", "awaiting_approval", "awaiting_answer",
                        "running")):
                return entry
        return None

    def _ai_remember_browser_anchor(self, prepared):
        """Anchor to the tab a page tool is about to work on.

        This happens at preparation time, before an approval can sit on
        screen.  If the user switches tabs while deciding, the re-check after
        approval sees the anchor and asks them to switch back instead of
        silently running the approved action on the new tab.
        """
        if not isinstance(prepared, dict):
            return
        if prepared.get("kind") == "browser_gate":
            return
        tab_id = str(prepared.get("tab_id") or "").strip()
        if tab_id:
            self._ai_browser_anchor = tab_id

    def _ai_apply_prepared(self, message, prepared):
        if not isinstance(message, dict) or not isinstance(prepared, dict):
            return
        for key in ("summary", "detail", "warning"):
            value = redact_text(str(prepared.get(key) or "")).strip()
            if value:
                message[key] = value
            else:
                message.pop(key, None)
        if prepared.get("kind") == "browser_gate":
            message["gate"] = redact_value({
                "reason": prepared.get("reason"),
                "choices": prepared.get("choices") or [],
                "question": prepared.get("question") or "",
            })
            question = redact_text(
                str(prepared.get("question") or "")).strip()
            if question:
                message["summary"] = question
        else:
            message.pop("gate", None)
        # The tool is being prepared again (after a gate or an approval), so
        # the previous result no longer describes what is about to run.
        message["content"] = ""

    def _ai_finalize_pending_tools(self, status, content):
        for entry in self._ai_pending_tool_messages():
            entry.pop("gate", None)
            self._ai_set_tool_status(entry, status, content)
