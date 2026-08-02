# -*- coding: utf-8 -*-
"""Rendering the conversation and its input row."""

import time

from gi.repository import Gtk, Adw, Gdk, GLib, Gio, Pango

from webstudio.app.workers import start_daemon_thread
from webstudio.secrets import redact_text
from webstudio.ui.a11y import describe_icon_controls




class AIChatViewMixin:
    """Renders messages, status and the composer input."""

    def render_ai_chat(self):
        """Show the whole conversation in the panel."""
        log = getattr(self, "ai_log", None)
        if log is None or not self._ai_chat_ready():
            return
        while child := log.get_first_child():
            log.remove(child)
        self.ai_status_row = None
        self.ai_status_label = None
        self.ai_rows = {}

        if not self.ai_chat:
            self.ai_stack.set_visible_child_name("empty")
        else:
            self.ai_stack.set_visible_child_name("messages")
            for message in self.ai_chat:
                role = str(message.get("role") or "user")
                if role == "tool":
                    self._add_ai_tool_message(message)
                else:
                    self._add_ai_message(
                        role,
                        str(message.get("content") or ""),
                        str(message.get("time") or ""),
                        message=message,
                    )
            self._ai_scroll_soon()
        self._ai_update_send_button()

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

    def _add_ai_message(self, role, content, when="", message=None):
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
        if mine:
            avatar.set_text("U")
            avatar.set_show_initials(True)
        else:
            avatar.set_icon_name(self._ai_avatar_icon(role))
        avatar.set_valign(Gtk.Align.START)

        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        column.set_hexpand(True)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        name = Gtk.Label(label=self.AI_NAMES.get(role, "AI"))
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
            more = Gtk.MenuButton(icon_name="view-more-symbolic")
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

        text = Gtk.Label(label=str(content))
        text.set_wrap(True)
        text.set_wrap_mode(Gtk.WrapMode.WORD)
        # The text is not allowed to run the whole width of the window: it
        # would be a hard line to read.
        text.set_max_width_chars(56)
        text.set_selectable(True)
        text.set_xalign(0.0)
        text.set_yalign(0.0)
        text.add_css_class("ai-text")

        bubble = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        bubble.add_css_class("ai-bubble")
        bubble.add_css_class("ai-bubble-mine" if mine else "ai-bubble-theirs")
        if not str(content).strip():
            # There is nothing to show yet, so no bubble is drawn.
            bubble.add_css_class("ai-bubble-empty")
        bubble.append(text)
        bubble.set_halign(Gtk.Align.END if mine else Gtk.Align.START)
        bubble.set_hexpand(False)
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
        self.ai_log.append(row)
        self._ai_keep_status_last()
        self._ai_scroll_soon()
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

    def _ai_row_for_message(self, message):
        """The row that shows a message, found by identity."""
        for parts in getattr(self, "ai_rows", {}).values():
            if parts.get("message") is message:
                return parts
        return None

    def _ai_message_rows(self):
        """The rows that show the messages, in the order of the conversation."""
        rows = []
        child = self.ai_log.get_first_child()
        while child is not None:
            if child is not self.ai_status_row:
                rows.append(child)
            child = child.get_next_sibling()
        return rows

    def _ai_keep_status_last(self):
        """Keep the activity line below the newest message or tool card."""
        row = self.ai_status_row
        if row is None or row.get_parent() is None:
            return
        if row.get_next_sibling() is None:
            return
        self.ai_log.remove(row)
        self.ai_log.append(row)

    def _set_ai_status(self, text):
        """Show or hide the line that says what the model is doing."""
        if not self._ai_chat_ready():
            return
        if not text:
            if self.ai_status_row is not None:
                self.ai_log.remove(self.ai_status_row)
            self.ai_status_row = None
            self.ai_status_label = None
            return
        # The waiting status is updated once a second with the elapsed time,
        # so keep the existing row and label instead of rebuilding them.
        if (self.ai_status_row is not None
                and self.ai_status_label is not None):
            self.ai_status_label.set_label(str(text))
            self._ai_keep_status_last()
            return
        if self.ai_status_row is not None:
            self.ai_log.remove(self.ai_status_row)
            self.ai_status_row = None
        self.ai_status_label = None
        self._show_ai_messages()
        label = Gtk.Label(label=str(text))
        label.set_xalign(0.0)
        label.set_wrap(True)
        # WORD_CHAR reports the whole text as its minimum width in GTK 4,
        # which makes the window grow instead of wrapping.  WORD has the
        # small minimum width that lets the label shrink to the chat width.
        label.set_wrap_mode(Gtk.WrapMode.WORD)
        # Keep the status line inside the same readable column as the
        # messages instead of letting a long provider or error name widen
        # the whole chat.
        label.set_max_width_chars(56)
        label.set_hexpand(True)
        label.add_css_class("ai-note")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        box.set_hexpand(True)
        box.set_margin_start(44)
        box.set_margin_end(16)
        box.set_margin_top(4)
        box.append(label)

        row = Gtk.ListBoxRow()
        row.set_selectable(False)
        row.add_css_class("ai-row")
        row.set_child(box)
        self.ai_log.append(row)
        self.ai_status_row = row
        self.ai_status_label = label
        self._ai_scroll_soon()

    def _ai_scroll_soon(self):
        """Scroll after the new row has been measured by the list."""
        GLib.idle_add(self._scroll_ai_to_end, True)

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

        While a run is working, a message is added to the chat immediately
        and handed to the model at its next call.  An empty field keeps the
        stop action on the same button.
        """
        text = self._ai_input_text()
        if text and getattr(self, "is_running", False):
            self._set_ai_status(
                "Stop the running automation before sending a message.")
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
        if button is not None:
            has_text = bool(self._ai_input_text())
            run_mode = bool(getattr(self, "is_running", False))
            stopping = self.ai_busy and not has_text
            if stopping:
                button.set_icon_name("media-playback-stop-symbolic")
                button.set_tooltip_text("Stop the answer")
                button.remove_css_class("suggested-action")
                button.add_css_class("destructive-action")
            else:
                button.set_icon_name(self._ai_send_icon())
                if run_mode:
                    button.set_tooltip_text(
                        "Stop the running automation to send a message")
                elif self.ai_busy:
                    button.set_tooltip_text(
                        "Send while the AI is working")
                else:
                    button.set_tooltip_text("Send")
                button.remove_css_class("destructive-action")
                button.add_css_class("suggested-action")
            # Run mode is read-only for the project.  Keep the same button
            # available as Stop while the AI is answering, but do not let a
            # new message reach the model during the automation.
            button.set_sensitive(stopping or not run_mode)
        clear = getattr(self, "ai_clear_btn", None)
        if clear is not None:
            # Clearing while the model is writing would lose the answer, and
            # there is nothing to clear when the conversation is empty.
            clear.set_sensitive(not self.ai_busy and bool(self.ai_chat))
        mode = getattr(self, "ai_mode_btn", None)
        if mode is not None:
            # The tools and instructions for a run are fixed when it starts.
            # Changing modes mid-run would make the visible mode disagree
            # with what the model was given, so wait for the run to finish.
            mode.set_sensitive(not self.ai_busy
                               and not self._ai_has_active_run())
        for parts in getattr(self, "ai_rows", {}).values():
            button = parts.get("more")
            if button is not None:
                # A message cannot be written again while the model is
                # writing an answer of its own.
                button.set_sensitive(
                    bool(parts.get("shown")) and not self.ai_busy)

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
        self._ai_run_id = getattr(self, "_ai_run_id", 0) + 1
        if getattr(self, "ai_busy", False):
            self.ai_cancel.set()
            self.ai_busy = False
        self.ai_run = None
        self._ai_resume_scheduled = False
        self._ai_force_send_after_resume = False
        self._ai_close_fallback_approval()
        self._ai_close_fallback_question()
        self.ai_chat = []
        self.ai_auto_approve_edits = False
        self._ai_browser_anchor = None
        self._ai_approval_waiters.clear()
        getattr(self, "_ai_answer_waiters", {}).clear()
        self._ai_clear_pending_user_messages()
        self.render_ai_chat()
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
