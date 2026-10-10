# -*- coding: utf-8 -*-
"""Saving and restoring the project's AI conversation."""

from webstudio.ai.ui import chat_pages





class AITranscriptMixin:
    """Persists the chat with the project."""

    def save_ai_chat(self):
        """Write the conversation into the project file."""
        try:
            self.save_app_state()
        except Exception as exc:
            print(f"Could not save the AI conversation: {exc}")

    def set_ai_chat(self, messages, ai_run=None):
        """Take on the conversation and unfinished run of a project."""
        cancel_compaction = getattr(
            self, "_ai_cancel_context_compaction", None)
        if callable(cancel_compaction):
            cancel_compaction(quiet=True)
        if getattr(self, "ai_busy", False):
            self.ai_cancel.set()
            self.ai_busy = False
            self._ai_update_send_button()
        # A worker from the old project must not land in this conversation.
        self._ai_run_id = getattr(self, "_ai_run_id", 0) + 1
        self._ai_resume_scheduled = False
        self._ai_force_send_after_resume = False
        self._ai_retry_pending = False
        self._ai_stopped_kind = None
        self._ai_close_fallback_approval()
        self._ai_close_fallback_question()
        self._ai_stop_model_wait_status()
        self._ai_status_text = ""
        self.ai_auto_approve_edits = False
        self.ai_auto_approve_runs = False
        self._ai_browser_anchor = None
        self._ai_approval_waiters.clear()
        getattr(self, "_ai_answer_waiters", {}).clear()
        self._ai_clear_pending_user_messages()
        self.ai_chat = list(messages or [])
        chat_pages.reset_window(self)
        active_run = (ai_run if isinstance(ai_run, dict)
                      and ai_run.get("active")
                      and not ai_run.get("cancelled") else None)
        self.ai_run = active_run
        self.render_ai_chat()
        self._ai_sync_status_bar()
        self._ai_update_send_button()
        if (active_run is not None
                and self._ai_chat_ready()):
            self._ai_schedule_resume()
