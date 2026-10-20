# -*- coding: utf-8 -*-
"""Editing and deleting a message row in the transcript."""

from gi.repository import Gtk, Gdk

from webstudio.ui.icons import Icon





class AIEditingMixin:
    """Edits and deletes messages in the chat transcript."""

    def _ai_set_menu_shown(self, row, shown):
        """The way out of a message is only there while it is looked at."""
        parts = self.ai_rows.get(row)
        if parts is None:
            return
        parts["shown"] = bool(shown)
        # The send button re-applies the per-message buttons on its next pass.
        self._ai_more_state = None
        button = parts.get("more")
        if button is None:
            return
        popover = button.get_popover()
        if popover is not None and popover.is_visible():
            # The menu is open: it does not go away under the pointer.
            return
        # A message cannot be written again while the model is writing.
        button.set_sensitive(shown and not self.ai_busy)
        if shown:
            button.add_css_class("ai-more-shown")
        else:
            button.remove_css_class("ai-more-shown")

    def on_ai_edit_message(self, row):
        """Let a message be written again."""
        parts = self.ai_rows.get(row)
        if parts is None or parts.get("view") is not None:
            return
        message = parts.get("message")
        if message is None:
            return
        label = parts["label"]

        # The text of the message becomes a field that can be written in.
        view = Gtk.TextView()
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.set_top_margin(4)
        view.set_bottom_margin(4)
        view.set_left_margin(4)
        view.set_right_margin(4)
        view.add_css_class("ai-text")
        buffer = view.get_buffer()
        buffer.set_text(str(message.get("content") or ""))

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(view)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_hexpand(True)
        scrolled.add_css_class("ai-editor")

        # The field is as wide as the message it stands in for, so that the
        # bubble does not jump about while it is written.  It grows with what
        # is written in it, up to a handful of lines.
        width = label.get_allocated_width() or 0
        scrolled.set_propagate_natural_height(True)
        scrolled.set_max_content_height(130)
        scrolled.set_size_request(max(200, min(width, 520)), 40)

        key_controller = Gtk.EventControllerKey.new()
        key_controller.connect("key-pressed", self._on_ai_edit_key_pressed)
        view.add_controller(key_controller)

        bubble = parts["bubble"]
        bubble.remove(label)
        bubble.append(scrolled)
        bubble.add_css_class("ai-bubble-editing")
        parts["view"] = view
        parts["editor"] = scrolled

        # The ways out of the edit: keep what was written, or leave the
        # message as it was.
        more = parts.get("more")
        if more is not None:
            more.set_visible(False)

        cancel = Gtk.Button(icon_name=Icon.UNDO)
        cancel.set_tooltip_text("Leave the message as it was")
        cancel.add_css_class("ai-edit")
        cancel.set_focus_on_click(False)
        cancel.set_valign(Gtk.Align.CENTER)
        cancel.connect("clicked", lambda *_: self.on_ai_cancel_edit(row))

        save = Gtk.Button(icon_name=Icon.SAVE)
        save.set_tooltip_text("Keep what was written")
        save.add_css_class("ai-edit")
        save.add_css_class("accent")
        save.set_focus_on_click(False)
        save.set_valign(Gtk.Align.CENTER)
        save.connect("clicked", lambda *_: self.on_ai_save_message(row))

        header = parts["header"]
        header.append(cancel)
        header.append(save)
        parts["cancel"] = cancel
        parts["save"] = save

        # The writing goes straight into the message that is being edited.
        view.grab_focus()
        buffer.place_cursor(buffer.get_end_iter())

    def _ai_reset_for_transcript_change(self):
        """Drop an unfinished run before the conversation is changed.

        Editing or deleting a turn invalidates whatever the old run was doing.
        Bumping the run id makes late worker callbacks harmless.
        """
        cancel_compaction = getattr(
            self, "_ai_cancel_context_compaction", None)
        if callable(cancel_compaction):
            cancel_compaction(quiet=True)
        self._ai_run_id = getattr(self, "_ai_run_id", 0) + 1
        if getattr(self, "ai_busy", False):
            cancel = getattr(self, "ai_cancel", None)
            if cancel is not None:
                cancel.set()
            self.ai_busy = False
        self.ai_run = None
        self._ai_resume_scheduled = False
        self._ai_force_send_after_resume = False
        self._ai_retry_pending = False
        self._ai_stopped_kind = None
        self._ai_stop_model_wait_status()
        self._ai_close_fallback_approval()
        self._ai_close_fallback_question()
        self._ai_approval_waiters.clear()
        getattr(self, "_ai_answer_waiters", {}).clear()
        self._ai_clear_pending_user_messages()
        self._ai_status_text = ""

    def _ai_drop_following(self, message, include):
        """Remove ``message`` (when asked) and everything after it."""
        from webstudio.ai.transcript_edit import truncate_messages

        return truncate_messages(self.ai_chat, message, include=include)

    def on_ai_save_message(self, row):
        """Keep what was written, then regenerate from that point."""
        parts = self.ai_rows.get(row)
        if parts is None:
            return
        view = parts.get("view")
        if view is None:
            return
        buffer = view.get_buffer()
        text = buffer.get_text(
            buffer.get_start_iter(), buffer.get_end_iter(), True)
        if not text.strip():
            # A message with nothing in it is no message at all.
            self._set_ai_status("A message cannot be empty.")
            return
        message = parts.get("message")
        if message is None:
            return
        message["content"] = text
        self._ai_end_edit(row)
        # An edited turn invalidates every later turn.  Keeping them would
        # make the model answer a conversation that the user no longer sees.
        self._ai_drop_following(message, include=False)
        self._ai_reset_for_transcript_change()
        self.render_ai_chat()
        self._ai_sync_status_bar()
        self.save_ai_chat()
        self._ai_send_request(
            continue_turn=str(message.get("role") or "") == "assistant")


    def on_ai_cancel_edit(self, row):
        """Leave the message as it was."""
        self._ai_end_edit(row)

    def _ai_end_edit(self, row):
        """Put the message back on the screen as it is."""
        parts = self.ai_rows.get(row)
        if parts is None:
            return
        bubble = parts["bubble"]

        # The field goes off the screen and the message takes its place.
        editor = parts.pop("editor", None)
        if editor is not None:
            parent = editor.get_parent()
            if parent is not None:
                parent.remove(editor)
        parts.pop("view", None)

        for name in ("save", "cancel"):
            button = parts.pop(name, None)
            if button is not None:
                parent = button.get_parent()
                if parent is not None:
                    parent.remove(button)
        more = parts.get("more")
        if more is not None:
            more.set_visible(True)

        label = parts["label"]
        if label.get_parent() is None:
            bubble.remove_css_class("ai-bubble-editing")
            bubble.append(label)
        message = parts.get("message") or {}
        content = str(message.get("content") or "")
        label.set_markdown(content)
        # The text of a message that can be picked does not come back picked.
        label.select_region(0, 0)
        if content.strip():
            bubble.remove_css_class("ai-bubble-empty")

        # The buttons that were pressed are gone, so the focus has to go
        # somewhere.  It goes back to the composer: left to itself it would
        # land on the message and pick all of it.
        composer = getattr(self, "ai_input", None)
        if composer is not None:
            composer.grab_focus()
        # Closing an edit can reveal a context that is now ready to compact.
        schedule = getattr(self, "_ai_schedule_context_meter", None)
        if callable(schedule):
            schedule()

    def _on_ai_edit_key_pressed(self, controller, keyval, _keycode, state):
        """Escape leaves the edit, Ctrl+Enter keeps what was written."""
        if keyval == Gdk.KEY_Escape:
            row = self._ai_row_of_view(controller.get_widget())
            if row is not None:
                self.on_ai_cancel_edit(row)
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and \
                state & Gdk.ModifierType.CONTROL_MASK:
            row = self._ai_row_of_view(controller.get_widget())
            if row is not None:
                self.on_ai_save_message(row)
            return True
        return False

    def _ai_row_of_view(self, view):
        """The row a field of a message belongs to."""
        if view is None:
            return None
        for row, parts in self.ai_rows.items():
            if parts.get("view") is view:
                return row
        return None

    def on_ai_delete_message(self, message):
        """Take a message and every later turn out of the conversation.

        The message is looked for by identity, so two messages that say the
        same thing are not confused with one another.  Deleting is truncation:
        a conversation cannot keep a reply whose prompt was removed.
        """
        removed = self._ai_drop_following(message, include=True)
        if not removed:
            return
        self._ai_reset_for_transcript_change()
        if not self.ai_chat:
            # An empty conversation has no edits to allow.
            self.ai_auto_approve_edits = False
            self.ai_auto_approve_runs = False
            self._ai_browser_anchor = None
        self.render_ai_chat()
        self._ai_sync_status_bar()
        self._ai_update_send_button()
        self.save_ai_chat()
