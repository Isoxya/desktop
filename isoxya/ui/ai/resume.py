# -*- coding: utf-8 -*-
"""Resuming an interrupted run and finishing the agent turn."""

import threading
import time

from gi.repository import GLib

from isoxya.ai.agent.prompts import build_system_prompt
from isoxya.ai.agent.tools.specs import tool_specs
from isoxya.ai import retry as ai_retry
from isoxya.ai.config import normalize_config, tool_calls_require_signatures
from isoxya.app.helpers import start_daemon_thread
from isoxya.secrets import redact_text

from isoxya.ui.ai.common import prepare_calls_on_main
from isoxya.ui.icons import Icon




class AIResumeMixin:
    """Resumes saved runs and closes the agent turn."""

    def _ai_resume_kind(self):
        """``retry`` after a failure, ``continue`` when the AI is idle."""
        if getattr(self, "ai_busy", False):
            return None
        if getattr(self, "_ai_retry_pending", False):
            # An automatic retry is already on its way.
            return None
        run = getattr(self, "ai_run", None)
        if isinstance(run, dict) and run.get("active") \
                and not run.get("cancelled"):
            status = str(run.get("status") or "").lower()
            if status in ("error", "interrupted"):
                return "retry"
            return "continue"
        kind = getattr(self, "_ai_stopped_kind", None)
        if kind in ("retry", "continue"):
            return kind
        # The control belongs at the bottom of the conversation whenever the
        # AI is idle.  A finished answer can be continued, and a new request
        # is only a click away.
        if getattr(self, "ai_chat", None):
            return "continue"
        return None

    def _ai_update_resume_button(self):
        """Show Retry/Continue exactly while the conversation needs it."""
        button = getattr(self, "ai_resume_btn", None)
        if button is None:
            return
        kind = self._ai_resume_kind()
        row = getattr(self, "ai_resume_row", None)
        log = getattr(self, "ai_log", None)
        was_shown = bool(row is not None
                         and row.get_visible()
                         and row.get_parent() is not None)
        button.set_visible(kind is not None)
        compaction = getattr(self, "_ai_compaction_active", None)
        if callable(compaction):
            button.set_sensitive(not compaction())
        bar = getattr(self, "ai_resume_bar", None)
        if bar is not None:
            bar.set_visible(kind is not None)
        if row is not None:
            if kind is None:
                row.set_visible(False)
                if row.get_parent() is not None:
                    row.get_parent().remove(row)
            else:
                row.set_visible(True)
                if log is not None and (row.get_parent() is not log
                                        or row.get_next_sibling() is not None):
                    if row.get_parent() is not None:
                        row.get_parent().remove(row)
                    log.append(row)
        if kind is None:
            return
        label = getattr(self, "ai_resume_label", None)
        icon = getattr(self, "ai_resume_icon", None)
        if kind == "retry":
            text, icon_name = "Retry", Icon.REFRESH
            tooltip = "Retry the AI after a failure"
        else:
            text, icon_name = "Continue", Icon.RUN
            tooltip = "Continue where the AI stopped"
        if label is not None:
            label.set_text(text)
        else:
            # A host without the themed icon+label child still gets a button
            # that says what it does.
            button.set_label(text)
        if icon is not None:
            icon.set_from_icon_name(icon_name)
        button.set_tooltip_text(tooltip)
        if not was_shown:
            scroll = getattr(self, "_ai_scroll_soon", None)
            if callable(scroll):
                scroll()

    def _ai_capture_scroll(self):
        """The conversation's vertical adjustment and current position."""
        scrolled = getattr(self, "ai_log_scrolled", None)
        if scrolled is None:
            return None, None
        adjustment = scrolled.get_vadjustment()
        if adjustment is None:
            return None, None
        return adjustment, adjustment.get_value()

    def _ai_restore_scroll_value(self, adjustment, value):
        """Put the conversation back where the user left it."""
        if adjustment is not None and value is not None:
            adjustment.set_value(value)
        return False

    def _ai_keep_scroll(self, adjustment, value):
        """Restore the scroll position after the focused row disappears.

        Removing the Retry/Continue row while it has focus can make GTK move
        focus and scroll the conversation away.  The button starts a new
        request rather than adding a message, so the view should stay put.
        """
        if adjustment is None:
            return
        GLib.idle_add(
            self._ai_restore_scroll_value, adjustment, value)
        GLib.timeout_add(
            50, self._ai_restore_scroll_value, adjustment, value)

    def on_ai_resume_clicked(self, button=None):
        """Retry a failed run, or continue one the user stopped."""
        compaction = getattr(self, "_ai_compaction_active", None)
        if callable(compaction) and compaction():
            return
        if getattr(self, "ai_busy", False):
            return
        adjustment, scroll_value = self._ai_capture_scroll()
        kind = self._ai_resume_kind()
        self._ai_stopped_kind = None
        run = getattr(self, "ai_run", None)
        if isinstance(run, dict):
            if not run.get("active") or run.get("cancelled"):
                run["active"] = True
                run["cancelled"] = False
            # A manual retry gets the full automatic retry budget again.
            run["retries"] = 0
            self._set_ai_status(
                "Continuing…" if kind == "continue" else "Retrying…")
            self._ai_resume_interrupted()
            self._ai_keep_scroll(adjustment, scroll_value)
            return
        if getattr(self, "ai_chat", None):
            self._ai_send_request(continue_turn=kind == "continue")
        self._ai_keep_scroll(adjustment, scroll_value)

    def _ai_schedule_resume(self):
        # The chat is now part of the main window, but an interrupted run
        # still only continues once its view is actually on screen.
        if not self._ai_chat_visible():
            return
        if getattr(self, "_ai_retry_pending", False):
            return
        if self._ai_resume_kind() == "retry":
            # A failed run waits for the user's Retry button instead of
            # surprising them with another request when they open the chat.
            self._ai_update_resume_button()
            return
        if getattr(self, "_ai_resume_scheduled", False):
            return
        self._ai_resume_scheduled = True
        GLib.idle_add(self._ai_resume_interrupted)

    def _ai_resume_interrupted(self, *_args):
        """Continue a run that the app or a tool interruption left unfinished."""
        self._ai_resume_scheduled = False
        force_send = bool(getattr(self, "_ai_force_send_after_resume", False))
        self._ai_retry_pending = False
        self._ai_stopped_kind = None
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
            self._ai_clear_page_guard()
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
            self._ai_clear_page_guard()
            self._ai_checkpoint(force=True)
            if force_send:
                self._ai_send_request()
            return False

        from isoxya.ai.agent import loop as agent_module
        from isoxya.ai import client as ai_module

        run_id = getattr(self, "_ai_run_id", 0) + 1
        self._ai_run_id = run_id
        self._ai_start_page_guard(run_id)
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

        config = normalize_config(getattr(self, "ai_config", None) or {})
        policy = self._ai_runtime_policy(config)
        trace = self._ai_new_trace(run_id)
        guard_state = (
            run.get("guard_state") if isinstance(run, dict) else None)
        save_guard_state = self._ai_guard_state_saver(run_id)

        def prepare_calls(calls):
            prepare_calls_on_main(self, calls, run_id)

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
                    extra_content = message.get("extra_content")
                    if isinstance(extra_content, dict) and extra_content:
                        call["extra_content"] = extra_content
                    try:
                        self._ai_run_tool(
                            call, run_id, cancel, message=message)
                    except agent_module.AgentCancelled:
                        raise
                provider_messages = ai_module.build_agent_messages(
                    self.ai_chat,
                    build_system_prompt(self, self._ai_mode()),
                    unsigned_tool_results_as_text=(
                        tool_calls_require_signatures(self.ai_config)))
                tools = tool_specs(self._ai_mode())
                run_context = self._ai_run_context(
                    run_id, self._ai_mode(), provider_messages, tools,
                    config=config, budget=policy.budget)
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
                    max_steps=policy.budget.max_rounds,
                    round_delay=config.get("round_delay", 0),
                    on_tool_calls=prepare_calls,
                    trace=trace,
                    policy=policy,
                    run_context=run_context,
                    guard_state=guard_state,
                    on_guard_state=save_guard_state,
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

    # While an answer streams, rendering may use about a quarter of the time:
    # after a flush that took ``c`` seconds the next one waits ``3c``.  Chunks
    # that arrive meanwhile are coalesced, so a long answer cannot make the
    # window stutter however big the block being written is.
    _STREAM_COST_FACTOR = 3.0
    _STREAM_MAX_WAIT = 0.25

    def _ai_flush_pending_streams(self):
        """Render the newest text for every stream that changed."""
        lock = getattr(self, "_ai_pending_lock", None)
        if lock is None:
            return False
        now = time.monotonic()
        wait = getattr(self, "_ai_stream_next", 0.0) - now
        if wait > 0.002:
            GLib.timeout_add(
                int(wait * 1000) + 1, self._ai_flush_pending_streams)
            return False
        with lock:
            pending = getattr(self, "_ai_pending_streams", None) or {}
            self._ai_pending_streams = {}
        for message, text, run_id in list(pending.values()):
            self._ai_show_agent_text(message, text, run_id)
        cost = time.monotonic() - now
        self._ai_stream_next = now + cost + min(
            self._STREAM_MAX_WAIT, cost * self._STREAM_COST_FACTOR)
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
                    message=message, follow=False)
        elif self._ai_chat_ready():
            parts = self._ai_row_for_message(message)
            if parts is not None:
                label = parts.get("label")
                if label is not None:
                    stream = getattr(label, "stream_markdown", None)
                    (stream or label.set_markdown)(text)
                bubble = parts.get("bubble")
                if bubble is not None and text.strip():
                    bubble.remove_css_class("ai-bubble-empty")
        self._scroll_ai_to_end(force=False)
        self._ai_checkpoint()
        schedule = getattr(self, "_ai_schedule_context_meter", None)
        if callable(schedule):
            schedule()
        return False

    def _ai_cancel_now(self):
        """Stop the active run without waiting for the worker or socket.

        The worker may be blocked in a connection attempt.  The UI has to be
        usable immediately, so finish the turn here and invalidate the worker's
        run id; any later callback from it is ignored.
        """
        self._ai_flush_pending_streams()
        run_id = getattr(self, "_ai_run_id", None)
        self._ai_retry_pending = False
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
        self._ai_persist_trace(run_id)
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
            self._ai_stopped_kind = "retry"
            explanation = self._ai_describe_error(error)
            run = getattr(self, "ai_run", None)
            config = dict(getattr(self, "ai_config", None) or {})
            policy = ai_retry.retry_config(config)
            retryable = self._ai_retryable_error(error, config)
            if isinstance(run, dict) and run.get("active"):
                retries = int(run.get("retries") or 0)
                if (retryable
                        and ai_retry.should_retry(error, retries, config)
                        and self._ai_chat_ready()):
                    run["retries"] = retries + 1
                    delay = ai_retry.retry_delay(retries + 1, config)
                    self._ai_set_run_status("interrupted", error)
                    self._ai_retry_pending = True
                    self._set_ai_status(
                        f"{explanation}\n\nRetrying in {delay:.1f}s "
                        f"({retries + 1}/{policy.attempts})…")
                    GLib.timeout_add(
                        max(1, int(round(delay * 1000))),
                        self._ai_resume_interrupted)
                else:
                    # The run stays saved and active.  Retry is always
                    # available, even when the error needs a settings change
                    # first, and a manual retry gets a fresh retry budget.
                    self._ai_retry_pending = False
                    run["retries"] = retries + 1
                    self._ai_set_run_status("error", error)
                    hint = ("Press Retry to try again."
                            if retryable
                            else "Fix the cause in AI Settings, then press "
                                 "Retry.")
                    self._set_ai_status(
                        f"{explanation}\n\n{hint}")
            else:
                self._ai_finalize_pending_tools(
                    "cancelled", "The run was interrupted.")
                self.ai_run = None
                self._set_ai_status(explanation)
        elif cancelled:
            self._ai_mark_assistant_complete(run_id)
            self._ai_finalize_pending_tools("cancelled", "Stopped by user.")
            self.ai_run = None
            self._ai_stopped_kind = "continue"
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
            self._ai_stopped_kind = None
            if not content:
                # A provider can finish without sending any text.  Never leave
                # the user with a tool card and then silence.
                from isoxya.ai.agent import loop as agent_module
                text = agent_module.EMPTY_REPLY_FALLBACK
                self._ai_show_agent_text(
                    {"role": "assistant", "time": self._ai_now()},
                    text,
                    run_id,
                )
                self._ai_mark_assistant_complete(run_id)
            self._set_ai_status(None)
        if not self._ai_has_active_run():
            self._ai_clear_page_guard(run_id)
        self._ai_checkpoint(force=True)
        if (not error and not cancelled
                and self._ai_has_pending_user_messages()):
            # The answer finished while another user message was waiting.
            # It is already in the chat, so start a fresh turn for it.
            self._ai_send_request()
        schedule = getattr(self, "_ai_schedule_context_meter", None)
        if callable(schedule):
            schedule()
        return False
