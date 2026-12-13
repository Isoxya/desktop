# -*- coding: utf-8 -*-
"""Rendering the conversation and its input row."""


from gi.repository import Gtk, Adw, Gdk, GLib, Gio

from isoxya.ai import labels as ai_labels
from isoxya.app.logging import get_logger
from isoxya.ui.ai import chat_pages
from isoxya.ui.ai.markdown_view import MarkdownView
from isoxya.secrets import redact_text
from isoxya.ui.a11y import describe_icon_controls
from isoxya.ui.shell.errors import clear_status_error

from isoxya.ui.icons import Icon

LOG = get_logger("ui.ai.chat_view")




class AIChatViewMixin:
    """Renders messages, status and the composer input."""

    def render_ai_chat(self):
        """Show the whole conversation in the panel."""
        log = getattr(self, "ai_log", None)
        if log is None or not self._ai_chat_ready():
            return
        while child := log.get_first_child():
            log.remove(child)
        chat_pages.clear_history(self)
        self.ai_status_row = None
        self.ai_status_label = None
        self.ai_earlier_row = None
        self.ai_rows = {}
        self.ai_tool_parts = {}
        self.ai_batch_rows = {}

        if not self.ai_chat:
            self.ai_stack.set_visible_child_name("empty")
        else:
            self.ai_stack.set_visible_child_name("messages")
            chat_pages.build_window(self)
            self._ai_scroll_soon()
        self._ai_update_send_button()
        update_context = getattr(self, "_ai_update_context_meter", None)
        if callable(update_context):
            update_context()

    def _show_ai_messages(self):
        """The conversation is what the window shows, once there is one.

        Without this the first message would be added to a list that is not
        on screen yet: the window would still be showing the empty page.
        """
        stack = getattr(self, "ai_stack", None)
        if stack is None or not self._ai_chat_ready():
            return
        if stack.get_visible_child_name() != "messages":
            stack.set_visible_child_name("messages")

    def _add_ai_message(self, role, content, when="", message=None,
                        follow=True):
        """Add one message to the panel.

        ``message`` is the message of the conversation that this row stands
        for, so that it can be changed or taken back out of it.  The row and
        the label of the text are returned, so that a message which is still
        being written can be updated in place.
        """
        if not self._ai_chat_ready():
            return None, None
        self._show_ai_messages()
        row = Gtk.ListBoxRow()
        row.set_selectable(False)
        row.add_css_class("ai-row")

        # What the user wrote sits on the right, what the model answered on
        # the left, the way a conversation reads.
        mine = role == "user"

        avatar = Adw.Avatar(size=28)
        display_name = ai_labels.sender_name(role, message)
        # Talk to the avatar in text even when an icon is drawn.  The text is
        # what Adw.Avatar uses to choose a colour, so the same sender keeps
        # the same colour after every rerender.
        avatar.set_text(ai_labels.avatar_text(role, message))
        if mine:
            avatar.set_show_initials(True)
        else:
            avatar.set_icon_name(self._ai_avatar_icon(role))
            avatar.set_show_initials(False)
        avatar.set_valign(Gtk.Align.START)

        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        column.set_hexpand(True)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        name = Gtk.Label(label=display_name)
        name.add_css_class("heading")
        name.add_css_class("accent")
        name.set_xalign(0.0)
        stamp = Gtk.Label(label=when)
        stamp.add_css_class("ai-time")
        stamp.set_halign(Gtk.Align.START)
        more = None
        if message is not None:
            # Writing the message again and taking it back are the two ways
            # out of it, and they sit together under one button.
            more = Gtk.MenuButton(icon_name=Icon.MORE)
            more.set_tooltip_text("More options")
            more.add_css_class("flat")
            more.add_css_class("ai-more")
            more.set_focus_on_click(False)
            more.set_valign(Gtk.Align.CENTER)

            group = Gio.SimpleActionGroup()
            edit_action = Gio.SimpleAction.new("edit", None)
            edit_action.connect(
                "activate", lambda *_: self.on_ai_edit_message(row))
            group.add_action(edit_action)
            delete_action = Gio.SimpleAction.new("delete", None)
            delete_action.connect(
                "activate", lambda *_: self.on_ai_delete_message(message))
            group.add_action(delete_action)
            more.insert_action_group("message", group)

            menu = Gio.Menu()
            menu.append("Edit Message", "message.edit")
            menu.append("Delete Message", "message.delete")
            more.set_menu_model(menu)

            # The button is only there while the message is looked at.
            more.set_sensitive(False)
            motion = Gtk.EventControllerMotion.new()
            motion.connect(
                "enter", lambda *_: self._ai_set_menu_shown(row, True))
            motion.connect(
                "leave", lambda *_: self._ai_set_menu_shown(row, False))
            row.add_controller(motion)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        if mine:
            if more is not None:
                header.append(more)
            header.append(spacer)
            header.append(stamp)
            header.append(name)
        else:
            header.append(name)
            header.append(stamp)
            header.append(spacer)
            if more is not None:
                header.append(more)
        column.append(header)

        text = MarkdownView(self._on_ai_link_activated)
        text.set_markdown(content)
        # The model's answer uses the full message column, so prose and tables
        # share the same edges.  The user's own message stays compact on the
        # right, the way a conversation reads.
        text.set_halign(Gtk.Align.START if mine else Gtk.Align.FILL)
        text.set_hexpand(not mine)
        text.set_valign(Gtk.Align.START)

        bubble = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        bubble.add_css_class("ai-bubble")
        bubble.add_css_class("ai-bubble-mine" if mine else "ai-bubble-theirs")
        if not str(content).strip():
            # There is nothing to show yet, so no bubble is drawn.
            bubble.add_css_class("ai-bubble-empty")
        bubble.append(text)
        bubble.set_halign(Gtk.Align.END if mine else Gtk.Align.FILL)
        bubble.set_hexpand(not mine)
        column.append(bubble)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        body.set_margin_start(16)
        body.set_margin_end(16)
        body.set_margin_top(6)
        body.set_margin_bottom(6)
        if mine:
            body.append(column)
            body.append(avatar)
        else:
            body.append(avatar)
            body.append(column)
        row.set_child(body)

        describe_icon_controls(row)
        # Capture this before appending: a new row makes the old bottom look
        # like the reader had scrolled up.
        follow_view = follow or self._ai_view_at_bottom()
        self._ai_append_row(row)
        self._ai_keep_status_last()
        # A user turn should always be brought into view.  Assistant text that
        # starts streaming later must not yank a reader back down if they have
        # scrolled up to reread something.
        self._ai_scroll_soon(follow_view)
        self.ai_rows[row] = {
            "kind": "message",
            "row": row,
            "message": message,
            "label": text,
            "bubble": bubble,
            "header": header,
            "more": more,
            "shown": False,
        }
        return row, text

    def _on_ai_link_activated(self, _label, uri):
        """Open a link from an AI answer without trusting every URL scheme."""
        uri = str(uri or "").strip()
        if not uri.lower().startswith(("http://", "https://", "mailto:")):
            return True
        try:
            Gtk.UriLauncher.new(uri).launch(self, None, None)
        except Exception as exc:
            LOG.warning("Could not open AI message link: %s", exc)
        return True

    def _ai_row_for_message(self, message):
        """The row that shows a message, found by identity.

        A grouped read-only call has its own sub-card inside the shared
        bubble, so that is the part that changes when its result arrives.
        """
        finder = getattr(self, "_ai_tool_parts_for", None)
        if callable(finder):
            parts = finder(message)
            if parts is not None:
                return parts
        for parts in getattr(self, "ai_rows", {}).values():
            if parts.get("message") is message:
                return parts
        return None

    def _ai_keep_status_last(self):
        """Keep the activity/resume controls below the newest message."""
        row = self.ai_status_row
        if row is not None and row.get_parent() is not None:
            if row.get_next_sibling() is not None:
                self.ai_log.remove(row)
                self.ai_log.append(row)
        # The Retry/Continue row belongs at the very bottom of the log so it
        # scrolls with the conversation instead of hovering over it.
        resume = getattr(self, "ai_resume_row", None)
        if (resume is not None
                and resume.get_parent() is self.ai_log
                and resume.get_next_sibling() is not None):
            self.ai_log.remove(resume)
            self.ai_log.append(resume)

    def _set_ai_status(self, text):
        """Show or clear the AI's activity line in the shared status bar.

        The conversation is only for the conversation.  What the model is
        doing belongs where every other activity message lives, and the
        status bar can also scroll text that is too wide for the window.
        """
        clear_status_error(self, sync=False)
        text = str(text or "").strip()
        self._ai_status_text = text
        self._ai_sync_status_bar()
        update_resume = getattr(self, "_ai_update_resume_button", None)
        if callable(update_resume):
            update_resume()

    def _ai_sync_status_bar(self):
        """Keep the status bar text and the visible line in step."""
        label = getattr(self, "status_label", None)
        if label is not None and not getattr(self, "is_running", False):
            label.set_text(getattr(self, "_ai_status_text", "") or "Ready")
        sync = getattr(self, "_sync_status_bar_mode", None)
        if callable(sync):
            sync()

    def _ai_view_at_bottom(self):
        """Whether the conversation is close enough to follow new text."""
        scrolled = getattr(self, "ai_log_scrolled", None)
        if scrolled is None:
            return True
        adjustment = scrolled.get_vadjustment()
        if adjustment is None:
            return True
        page = adjustment.get_page_size()
        if page <= 0:
            return True
        return (adjustment.get_value() + page
                >= adjustment.get_upper() - 24)

    def _ai_append_row(self, row):
        """Add a row at the end of the log, or collect it while earlier
        messages are being built to go above the ones already there."""
        staging = getattr(self, "_ai_staging", None)
        if staging is not None:
            staging.append(row)
        else:
            self.ai_log.append(row)

    def _ai_scroll_soon(self, force=True):
        """Scroll after the new row has been measured by the list."""
        if getattr(self, "_ai_staging", None) is not None:
            return
        GLib.idle_add(self._scroll_ai_to_end, force)

    def _scroll_ai_to_end(self, force=True):
        """Keep the newest message in sight.

        While an answer is being written the view follows it along, but not
        when the reader has scrolled back to look at something older.
        """
        scrolled = getattr(self, "ai_log_scrolled", None)
        if scrolled is None or not self._ai_chat_ready():
            return
        adjustment = scrolled.get_vadjustment()
        if adjustment is None:
            return
        upper = adjustment.get_upper()
        page = adjustment.get_page_size()
        value = adjustment.get_value()
        if not force and page > 0 and value + page < upper - 24:
            return
        adjustment.set_value(upper)

    def _ai_input_text(self):
        """The text in the composer, without surrounding whitespace."""
        view = getattr(self, "ai_input", None)
        if view is None:
            return ""
        buf = view.get_buffer()
        return buf.get_text(
            buf.get_start_iter(), buf.get_end_iter(), True).strip()

    def on_ai_send_clicked(self, button):
        """Send what is in the composer, or stop when the field is empty.

        While the AI is working, a message is added to the chat immediately
        and handed to the model at its next call.  A message sent during an
        automation run is still saved; the AI answers it without starting a
        conflicting run.  An empty field keeps the stop action on the same
        button.
        """
        text = self._ai_input_text()
        compaction_active = getattr(self, "_ai_compaction_active", None)
        if callable(compaction_active) and compaction_active():
            return
        if not text:
            if self.ai_busy:
                self.on_ai_stop_clicked(button)
            return

        buf = self.ai_input.get_buffer()
        buf.set_text("")
        stamp = self._ai_now()
        text = redact_text(text)
        message = {"role": "user", "content": text, "time": stamp}
        self.ai_chat.append(message)
        self._add_ai_message("user", text, stamp, message=message)
        schedule_context = getattr(self, "_ai_schedule_context_meter", None)
        if callable(schedule_context):
            schedule_context()
        if self.ai_busy:
            # The active run will pick this up before its next model call.
            self._ai_queue_user_message(message)
            self._set_ai_status(
                "Message queued. The AI will see it after the current step.")
        else:
            # A new user turn starts from whichever browser tab is visible
            # now.  A queued message must not move the anchor of a run that
            # is already working.
            self._ai_browser_anchor = None
            self._ai_clear_pending_user_messages()
            self._ai_send_request()
        self.save_ai_chat()

    def on_ai_stop_clicked(self, button):
        """Stop the answer immediately, even while a connection is opening."""
        if not self.ai_busy:
            return
        self._ai_cancel_now()

    def _ai_update_send_button(self):
        """Send the message, or stop the answer when the field is empty."""
        if not self._ai_chat_ready():
            return
        button = getattr(self, "ai_send_btn", None)
        compaction_active = getattr(self, "_ai_compaction_active", None)
        compacting = bool(
            callable(compaction_active) and compaction_active())
        if button is not None:
            has_text = bool(self._ai_input_text())
            run_mode = bool(getattr(self, "is_running", False))
            stopping = self.ai_busy and not has_text and not compacting
            if stopping:
                button.set_icon_name(Icon.STOP)
                button.set_tooltip_text("Stop the answer")
                button.remove_css_class("suggested-action")
                button.add_css_class("destructive-action")
            else:
                button.set_icon_name(self._ai_send_icon())
                if compacting:
                    button.set_tooltip_text(
                        "Summarizing older messages to free context…")
                elif run_mode:
                    button.set_tooltip_text(
                        "Send while the automation is running")
                elif self.ai_busy:
                    button.set_tooltip_text(
                        "Send while the AI is working")
                else:
                    button.set_tooltip_text("Send")
                button.remove_css_class("destructive-action")
                button.add_css_class("suggested-action")
            if not compacting and getattr(self, "ai_chat", None):
                button.set_tooltip_text(
                    f"{button.get_tooltip_text()}\n"
                    "Right-click to compact the conversation.")
            if not compacting:
                context_tooltip = getattr(
                    self, "_ai_context_tooltip", None)
                note = context_tooltip() if callable(context_tooltip) else ""
                if note:
                    button.set_tooltip_text(
                        f"{button.get_tooltip_text()}\n{note}")
            # Run mode is read-only for the project, but the chat is not:
            # a typed message is queued during an AI run and starts a normal
            # answer when the automation was started by the user.  An empty
            # field in a user run has no action to offer.
            button.set_sensitive(bool(has_text) or stopping or not run_mode)
            if compacting:
                button.set_sensitive(False)
        resume = getattr(self, "_ai_update_resume_button", None)
        if callable(resume):
            resume()
        clear = getattr(self, "ai_clear_btn", None)
        if clear is not None:
            # Clearing while the model is writing would lose the answer, and
            # there is nothing to clear when the conversation is empty.
            clear.set_sensitive(
                not self.ai_busy and not compacting and bool(self.ai_chat))
        mode = getattr(self, "ai_mode_btn", None)
        if mode is not None:
            # The tools and instructions for a run are fixed when it starts.
            # Changing modes mid-run would make the visible mode disagree
            # with what the model was given, so wait for the run to finish.
            mode.set_sensitive(
                not self.ai_busy and not compacting
                and not self._ai_has_active_run())
        # The per-message buttons only change with the run state or the rows
        # themselves, so a meter tick during streaming skips the loop.
        rows = getattr(self, "ai_rows", {})
        state = (bool(self.ai_busy), compacting, id(rows), len(rows))
        if state == getattr(self, "_ai_more_state", None):
            return
        self._ai_more_state = state
        for parts in rows.values():
            button = parts.get("more")
            if button is not None:
                # A message cannot be written again while the model is
                # writing an answer of its own.
                button.set_sensitive(
                    bool(parts.get("shown")) and not self.ai_busy
                    and not compacting)

    def on_ai_clear_clicked(self, button):
        """Ask before throwing the conversation away."""
        if not self.ai_chat:
            return
        dialog = Adw.AlertDialog(
            heading="Clear the conversation?",
            body="Every message in this conversation is deleted, and this "
                 "cannot be undone.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("clear", "Clear")
        dialog.set_response_appearance(
            "clear", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_ai_clear_response)
        self.ai_clear_dialog = dialog
        dialog.present(self)

    def _on_ai_clear_response(self, dialog, response):
        """Do what the answer to the question says."""
        if getattr(self, "ai_clear_dialog", None) is dialog:
            self.ai_clear_dialog = None
        if response != "clear":
            return
        cancel_compaction = getattr(
            self, "_ai_cancel_context_compaction", None)
        if callable(cancel_compaction):
            cancel_compaction(quiet=True)
        self._ai_run_id = getattr(self, "_ai_run_id", 0) + 1
        if getattr(self, "ai_busy", False):
            self.ai_cancel.set()
            self.ai_busy = False
        self.ai_run = None
        self._ai_resume_scheduled = False
        self._ai_force_send_after_resume = False
        self._ai_retry_pending = False
        self._ai_stopped_kind = None
        self._ai_close_fallback_approval()
        self._ai_close_fallback_question()
        self.ai_chat = []
        self._ai_browser_anchor = None
        self._ai_approval_waiters.clear()
        getattr(self, "_ai_answer_waiters", {}).clear()
        self._ai_clear_pending_user_messages()
        self._ai_status_text = ""
        self.render_ai_chat()
        self._ai_sync_status_bar()
        self._ai_checkpoint(force=True)

    def _on_ai_input_changed(self, buffer):
        """The hint disappears as soon as something is written."""
        hint = getattr(self, "ai_input_hint", None)
        if hint is not None:
            hint.set_visible(buffer.get_char_count() == 0)
        # While a run is working, the same button is Send when there is text
        # to queue and Stop when the field is empty.
        self._ai_update_send_button()

    def _on_ai_input_key_pressed(self, controller, keyval, _keycode, state):
        """Enter sends the message, Shift+Enter writes a new line."""
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if state & Gdk.ModifierType.SHIFT_MASK:
                return False
            # Enter sends a message even while the model is working.  With
            # an empty field, the button itself is the stop control.
            if self._ai_input_text():
                self.on_ai_send_clicked(self.ai_send_btn)
            return True
        return False
