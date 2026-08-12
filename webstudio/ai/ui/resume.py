# -*- coding: utf-8 -*-
"""Resuming an interrupted run and finishing the agent turn."""

import threading
import time

from gi.repository import GLib

from webstudio.ai.agent.prompts import build_system_prompt
from webstudio.ai.agent.tools.specs import tool_specs
from webstudio.app.workers import start_daemon_thread
from webstudio.secrets import redact_text




class AIResumeMixin:
    """Resumes saved runs and closes the agent turn."""

    def _ai_schedule_resume(self):
        # The chat is now part of the main window, but an interrupted run
        # still only continues once its view is actually on screen.
        if not self._ai_chat_visible():
            return
        if getattr(self, "_ai_resume_scheduled", False):
            return
        self._ai_resume_scheduled = True
        GLib.idle_add(self._ai_resume_interrupted)

    def _ai_resume_interrupted(self, *_args):
        """Continue a run that the app or a tool interruption left unfinished."""
        self._ai_resume_scheduled = False
        force_send = bool(getattr(self, "_ai_force_send_after_resume", False))
        if getattr(self, "ai_busy", False):
            return False
        if not self._ai_chat_visible():
            return False
        if not self._ai_has_active_run():
            self._ai_force_send_after_resume = False
            if force_send:
                self._ai_send_request()
            return False
        if not getattr(self, "ai_chat", None):
            self._ai_force_send_after_resume = False
            self.ai_run = None
            self._ai_checkpoint(force=True)
            return False

        last = self.ai_chat[-1] if self.ai_chat else None
        pending = self._ai_pending_tool_messages()
        if (not pending and isinstance(last, dict)
                and str(last.get("role") or "") == "assistant"
                and not last.get("incomplete")):
            # The answer was completely written but the final bookkeeping did
            # not run before the app stopped.  It is already done.
            self._ai_mark_assistant_complete()
            self.ai_run = None
            self._ai_force_send_after_resume = False
            self._ai_checkpoint(force=True)
            if force_send:
                self._ai_send_request()
            return False

        from webstudio.ai.agent import loop as agent_module
        from webstudio.ai.agent.tools.browser import (
            browser_gate_accepted, resolve_browser_gate,
        )
        from webstudio.ai.agent.tools.common import ToolError
        from webstudio.ai.agent.tools.registry import execute_tool, prepare_tool
        from webstudio.ai import client as ai_module

        run_id = getattr(self, "_ai_run_id", 0) + 1
        self._ai_run_id = run_id
        self.ai_busy = True
        cancel = threading.Event()
        self.ai_cancel = cancel
        # The resumed provider conversation is rebuilt from the saved chat,
        # which already contains every queued user message.
        self._ai_clear_pending_user_messages()

        # Keep the partial text visible, but make it clear to the provider
        # that it is not a finished assistant turn.  The new run writes a
        # fresh answer instead.
        for entry in self.ai_chat:
            if (str(entry.get("role") or "") == "assistant"
                    and entry.get("incomplete")):
                entry["incomplete"] = False
                entry["interrupted"] = True

        self._ai_force_send_after_resume = False
        run = self.ai_run
        run["active"] = True
        run["cancelled"] = False
        run["run_id"] = str(run_id)
        self._ai_set_run_status("tools" if pending else "model")
        self._ai_update_send_button()
        self._ai_show_run_status()
        self._ai_checkpoint(force=True)

        def prepare_calls(calls):
            self._ai_call_main(
                lambda: self._ai_prepare_tool_calls(calls, run_id))

        def work():
            error = None
            result = None
            try:
                for message in pending:
                    if cancel.is_set():
                        raise agent_module.AgentCancelled()
                    status = str(message.get("status") or "").lower()
                    if status == "running":
                        # It may have applied some of its commands or browser
                        # action.  Rerunning it could duplicate that, so hand
                        # the model a clear interruption result and let it
                        # inspect whatever it was working on.
                        interrupted = (
                            self.AI_INTERRUPTED_BROWSER_TEXT
                            if str(message.get("name") or "").startswith(
                                "browser_")
                            else self.AI_INTERRUPTED_TOOL_TEXT)
                        self._ai_call_main(
                            lambda m=message, text=interrupted:
                                self._ai_set_tool_status(m, "error", text))
                        continue
                    call = {
                        "id": str(message.get("id") or ""),
                        "name": str(message.get("name") or "tool"),
                        "arguments": message.get("arguments")
                        if isinstance(message.get("arguments"), dict) else {},
                    }
                    try:
                        self._ai_run_tool(
                            call, run_id, cancel, message=message)
                    except agent_module.AgentCancelled:
                        raise
                provider_messages = ai_module.build_agent_messages(
                    self.ai_chat,
                    build_system_prompt(self, self._ai_mode()))
                tools = tool_specs(self._ai_mode())
                config = dict(getattr(self, "ai_config", None) or {})
                result = agent_module.run_agent(
                    provider_messages,
                    tools,
                    lambda messages, definitions, on_chunk, should_stop:
                        self._ai_call_model(
                            config, messages, definitions, on_chunk,
                            should_stop),
                    lambda call: self._ai_run_tool(call, run_id, cancel),
                    lambda message, text: GLib.idle_add(
                        self._ai_queue_agent_text, message, text, run_id),
                    should_stop=cancel.is_set,
                    max_steps=config.get("max_rounds"),
                    round_delay=config.get("round_delay", 0),
                    on_tool_calls=prepare_calls,
                )
            except Exception as exc:
                error = str(exc)
            GLib.idle_add(self._ai_finish_agent, result, error, run_id)

        try:
            start_daemon_thread(work)
        except Exception as exc:
            self._ai_finish_agent(None, str(exc), run_id)
        return False

    def _ai_queue_agent_text(self, message, text, run_id=None):
        """Coalesce streamed chunks into one render per idle turn."""
        lock = getattr(self, "_ai_pending_lock", None)
        if lock is None:
            lock = threading.RLock()
            self._ai_pending_lock = lock
        with lock:
            pending = getattr(self, "_ai_pending_streams", None)
            if pending is None:
                pending = {}
                self._ai_pending_streams = pending
            schedule = not pending
            pending[(id(message), run_id)] = (
                message, str(text or ""), run_id)
        if schedule:
            GLib.idle_add(self._ai_flush_pending_streams)
        return False

    def _ai_flush_pending_streams(self):
        """Render the newest text for every stream that changed."""
        lock = getattr(self, "_ai_pending_lock", None)
        if lock is None:
            return False
        with lock:
            pending = getattr(self, "_ai_pending_streams", None) or {}
            self._ai_pending_streams = {}
        for message, text, run_id in list(pending.values()):
            self._ai_show_agent_text(message, text, run_id)
        return False

    def _ai_show_agent_text(self, message, text, run_id=None):
        """Show what the model has written so far."""
        if (run_id is not None
                and run_id != getattr(self, "_ai_run_id", None)):
            return False
        text = redact_text(str(text or ""))
        message["content"] = text
        if run_id is not None and not message.get("run_id"):
            message["run_id"] = str(run_id)
        if not message.get("id"):
            message["id"] = self._ai_new_message_id()
        message["incomplete"] = True
        self._ai_set_run_status("model")
        if text.strip():
            self._ai_mark_model_answering()

        already = any(entry is message for entry in self.ai_chat)
        if not already:
            if not text.strip():
                return False
            self.ai_chat.append(message)
            if self._ai_chat_ready():
                self._add_ai_message(
                    "assistant", text, str(message.get("time") or ""),
                    message=message)
        elif self._ai_chat_ready():
            parts = self._ai_row_for_message(message)
            if parts is not None:
                label = parts.get("label")
                if label is not None:
                    label.set_label(text)
                bubble = parts.get("bubble")
                if bubble is not None and text.strip():
                    bubble.remove_css_class("ai-bubble-empty")
        self._scroll_ai_to_end(force=False)
        self._ai_checkpoint()
        return False

    def _ai_cancel_now(self):
        """Stop the active run without waiting for the worker or socket.

        The worker may be blocked in a connection attempt.  The UI has to be
        usable immediately, so finish the turn here and invalidate the worker's
        run id; any later callback from it is ignored.
        """
        self._ai_flush_pending_streams()
        run_id = getattr(self, "_ai_run_id", None)
        cancel = getattr(self, "ai_cancel", None)
        if cancel is not None:
            cancel.set()
        run = getattr(self, "ai_run", None)
        if isinstance(run, dict):
            run["cancelled"] = True
            run["active"] = False
            run["status"] = "cancelled"
            run["updated_at"] = self._ai_run_stamp()
        self._ai_checkpoint(force=True)
        self._ai_finish_agent(
            {"content": "", "cancelled": True}, None, run_id,
            clear_cancel=False)
        # Late GLib callbacks from the stopped worker must not touch this
        # conversation or a new run that started in the meantime.
        self._ai_run_id = int(run_id or 0) + 1

    def _ai_finish_agent(self, result, error, run_id=None, clear_cancel=True):
        """Put the chat back in the hands of the user."""
        self._ai_flush_pending_streams()
        if (run_id is not None
                and run_id != getattr(self, "_ai_run_id", None)):
            return False
        self.ai_busy = False
        cancel = getattr(self, "ai_cancel", None)
        if clear_cancel and cancel is not None:
            cancel.clear()
        self._ai_update_send_button()
        self._ai_close_fallback_approval()
        self._ai_close_fallback_question()
        self._ai_stop_model_wait_status()

        cancelled = isinstance(result, dict) and bool(result.get("cancelled"))
        if error:
            explanation = self._ai_describe_error(error)
            run = getattr(self, "ai_run", None)
            retryable = self._ai_retryable_error(error)
            if isinstance(run, dict) and run.get("active"):
                retries = int(run.get("retries") or 0)
                run["retries"] = retries + 1
                if not retryable:
                    # A missing model, a rejected key, or a malformed
                    # request will not fix itself. Stop the saved run so the
                    # next message is a fresh attempt after the user changes
                    # the settings.
                    self._ai_set_run_status("error", error)
                    run["active"] = False
                    self._ai_finalize_pending_tools(
                        "cancelled", "The model could not continue.")
                    self.ai_run = None
                    self._set_ai_status(explanation)
                elif retries < 1 and self._ai_chat_ready():
                    # One automatic retry covers a dropped connection or a
                    # provider hiccup.
                    self._ai_set_run_status("interrupted", error)
                    self._set_ai_status(
                        f"{explanation}\n\nRetrying once…")
                    GLib.timeout_add_seconds(
                        2, self._ai_resume_interrupted)
                else:
                    self._ai_set_run_status("interrupted", error)
                    self._set_ai_status(
                        f"{explanation}\n\nIt will continue when the chat "
                        "is opened again.")
            else:
                self._ai_finalize_pending_tools(
                    "cancelled", "The run was interrupted.")
                self.ai_run = None
                self._set_ai_status(explanation)
        elif cancelled:
            self._ai_mark_assistant_complete(run_id)
            self._ai_finalize_pending_tools("cancelled", "Stopped by user.")
            self.ai_run = None
            # The queued messages stay in the conversation, but stopping
            # must not immediately start another run for them.
            self._ai_clear_pending_user_messages()
            self._set_ai_status("The answer was stopped.")
        else:
            self._ai_mark_assistant_complete(run_id)
            self._ai_finalize_pending_tools(
                "cancelled",
                "The run finished before this tool produced a result.")
            content = ""
            if isinstance(result, dict):
                content = str(result.get("content") or "").strip()
            self.ai_run = None
            if not content:
                # A provider can finish without sending any text.  Never leave
                # the user with a tool card and then silence.
                from webstudio.ai.agent import loop as agent_module
                text = agent_module.EMPTY_REPLY_FALLBACK
                self._ai_show_agent_text(
                    {"role": "assistant", "time": self._ai_now()},
                    text,
                    run_id,
                )
                self._ai_mark_assistant_complete(run_id)
            self._set_ai_status(None)
        self._ai_checkpoint(force=True)
        if (not error and not cancelled
                and self._ai_has_pending_user_messages()):
            # The answer finished while another user message was waiting.
            # It is already in the chat, so start a fresh turn for it.
            self._ai_send_request()
        return False
