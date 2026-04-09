# -*- coding: utf-8 -*-
"""The AI chat panel.

The panel lives in the same slot as the embedded browser, so only one of the
two is on screen at a time.  What is said in the chat belongs to the project:
the conversation is written to the project file next to the actions and the
variables, so it is there again the next time the project is opened.

The look follows a GNOME chat room: an avatar beside every message, the name
of the sender in bold above the text, and the text itself plain and quiet.
"""
import threading

from gi.repository import Gtk, Adw, Gdk, GLib, Gio


class AIPanelMixin:
    """Builds and drives the AI chat panel."""

    # The panel toggle in the header bar.  The browser uses a web glyph, so
    # the chat needs one of its own to tell the two panels apart.
    AI_SIDEBAR_ICON = "chat-message-new-symbolic"

    # Who is talking: the name shown above the message and the avatar beside
    # it.  The user gets the everyday profile avatar, the model a mark of its
    # own so the two are told apart at a glance.
    AI_NAMES = {"user": "User", "assistant": "AI"}
    AI_AVATARS = {
        "user": "avatar-default-symbolic",
        "assistant": "starred-symbolic",
    }

    # The glyph that sends the message.  Not every theme has the paper
    # plane, so the one that means the same thing stands in for it.
    AI_SEND_ICONS = ("paper-plane-symbolic", "send-to-symbolic")

    @classmethod
    def _ai_send_icon(cls):
        """The name of the glyph that sends the message."""
        try:
            theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        except Exception:
            return cls.AI_SEND_ICONS[-1]
        for name in cls.AI_SEND_ICONS:
            if theme.has_icon(name):
                return name
        return "document-send-symbolic"

    @staticmethod
    def _ai_set_text_cursor(widget):
        """Give a widget the cursor that says that text goes in here."""
        try:
            cursor = Gdk.Cursor.new_from_name("text", None)
        except Exception:
            return
        if cursor is not None:
            widget.set_cursor(cursor)

    # -- building ------------------------------------------------------------ #
    def _build_ai_chat_window(self):
        """Build the AI chat in a dedicated window."""
        if not hasattr(self, "ai_busy"):
            self.ai_busy = False
        if not hasattr(self, "ai_cancel"):
            self.ai_cancel = threading.Event()
        # The status line belongs to the window that is being built.
        self.ai_status_row = None
        self.ai_clear_dialog = None
        self.ai_rows = {}
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(True)
        header.set_show_start_title_buttons(True)
        title = Adw.WindowTitle(title="AI Chat")
        header.set_title_widget(title)

        self.ai_clear_btn = Gtk.Button(icon_name="edit-clear-all-symbolic")
        self.ai_clear_btn.set_tooltip_text("Clear the conversation")
        self.ai_clear_btn.connect("clicked", self.on_ai_clear_clicked)
        header.pack_end(self.ai_clear_btn)

        toolbar.add_top_bar(header)

        self.ai_stack = Gtk.Stack()
        self.ai_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.ai_stack.add_named(self._build_ai_empty(), "empty")
        self.ai_stack.add_named(self._build_ai_log(), "messages")
        toolbar.set_content(self.ai_stack)
        toolbar.add_bottom_bar(self._build_ai_composer())

        window = Adw.Window(transient_for=self)
        window.set_default_size(420, 600)
        window.set_size_request(380, 400)
        window.set_content(toolbar)
        window.connect("close-request", self._on_ai_chat_window_close)
        self.ai_chat_window = window
        self.render_ai_chat()
        return window

    def _on_ai_chat_window_close(self, window):
        self.ai_chat_window = None
        # An answer that is still being written has nowhere to show itself, so
        # the request is dropped.  What it managed to write is still kept.
        if getattr(self, "ai_busy", False):
            self.ai_cancel.set()
        return False

    def _build_ai_empty(self):
        """What the panel shows before anything has been said."""
        page = Adw.StatusPage(
            icon_name="chat-message-new-symbolic",
            title="Start the Conversation",
            description="Ask what to automate, or what to look for.\n"
                        "The conversation is saved with the project.",
        )
        page.set_vexpand(True)
        page.set_valign(Gtk.Align.CENTER)
        return page

    def _build_ai_log(self):
        """The list of what has been said."""
        self.ai_log = Gtk.ListBox()
        self.ai_log.set_selection_mode(Gtk.SelectionMode.NONE)
        self.ai_log.set_valign(Gtk.Align.START)
        self.ai_log.add_css_class("ai-chat")

        # The AI window is small enough that it needs its own margins, and the
        # messages must not stretch the whole width.
        self.ai_log.set_margin_start(8)
        self.ai_log.set_margin_end(8)
        self.ai_log.set_margin_top(4)
        self.ai_log.set_margin_bottom(4)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(self.ai_log)
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.ai_log_scrolled = scrolled
        return scrolled

    def _build_ai_composer(self):
        """The bar at the bottom: what is typed and sent."""
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.set_margin_start(10)
        bar.set_margin_end(10)
        bar.set_margin_top(6)
        bar.set_margin_bottom(6)

        # The field the message is written in.  It is a card of its own, so
        # the button that sends stands clear of it.
        field = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        field.add_css_class("composer-bar")
        field.set_hexpand(True)

        self.ai_input = Gtk.TextView()
        self.ai_input.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.ai_input.set_top_margin(4)
        self.ai_input.set_bottom_margin(4)
        self.ai_input.set_left_margin(4)
        self.ai_input.set_right_margin(4)
        self.ai_input.get_buffer().connect("changed", self._on_ai_input_changed)

        input_scrolled = Gtk.ScrolledWindow()
        input_scrolled.set_child(self.ai_input)
        # The field grows with what is written in it, up to a handful of
        # lines, and then it scrolls.
        input_scrolled.set_propagate_natural_height(True)
        input_scrolled.set_max_content_height(130)
        input_scrolled.set_size_request(-1, 38)
        input_scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        input_scrolled.set_hexpand(True)
        input_scrolled.set_valign(Gtk.Align.CENTER)
        input_scrolled.add_css_class("composer-frame")

        # The hint sits behind the text and steps aside once something is
        # written, the same way the field list in the action editor does it.
        self.ai_input_hint = Gtk.Label(
            label="Ask what to automate, or what to look for…")
        self.ai_input_hint.set_halign(Gtk.Align.START)
        self.ai_input_hint.set_valign(Gtk.Align.CENTER)
        self.ai_input_hint.set_margin_start(10)
        self.ai_input_hint.set_can_focus(False)
        self.ai_input_hint.set_selectable(False)
        self.ai_input_hint.add_css_class("dim-label")
        self.ai_input_hint.add_css_class("composer-hint")
        # The hint lies over the field, so it wears the cursor of the field:
        # where the text would be written, the cursor says so.
        self._ai_set_text_cursor(self.ai_input_hint)
        self._ai_set_text_cursor(field)

        overlay = Gtk.Overlay()
        overlay.set_child(input_scrolled)
        overlay.add_overlay(self.ai_input_hint)

        key_controller = Gtk.EventControllerKey.new()
        key_controller.connect("key-pressed", self._on_ai_input_key_pressed)
        self.ai_input.add_controller(key_controller)

        field.append(overlay)
        bar.append(field)

        # The button that sends the message, outside of the field.
        self.ai_send_btn = Gtk.Button(icon_name=self._ai_send_icon())
        self.ai_send_btn.set_tooltip_text("Send")
        self.ai_send_btn.add_css_class("suggested-action")
        self.ai_send_btn.add_css_class("circular")
        self.ai_send_btn.set_valign(Gtk.Align.CENTER)
        self.ai_send_btn.connect("clicked", self.on_ai_send_clicked)
        bar.append(self.ai_send_btn)

        return bar

    # -- the conversation ---------------------------------------------------- #
    def render_ai_chat(self):
        """Show the whole conversation in the panel."""
        log = getattr(self, "ai_log", None)
        if log is None:
            return
        while child := log.get_first_child():
            log.remove(child)
        self.ai_status_row = None
        self.ai_rows = {}

        if not self.ai_chat:
            self.ai_stack.set_visible_child_name("empty")
        else:
            self.ai_stack.set_visible_child_name("messages")
            for message in self.ai_chat:
                self._add_ai_message(
                    str(message.get("role") or "user"),
                    str(message.get("content") or ""),
                    str(message.get("time") or ""),
                    message=message,
                )
            self._scroll_ai_to_end()
        self._ai_update_send_button()

    def _show_ai_messages(self):
        """The conversation is what the window shows, once there is one.

        Without this the first message would be added to a list that is not
        on screen yet: the window would still be showing the empty page.
        """
        stack = getattr(self, "ai_stack", None)
        if stack is None:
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
            avatar.set_icon_name(self.AI_AVATARS.get(role, "starred-symbolic"))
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

        self.ai_log.append(row)
        self._scroll_ai_to_end()
        self.ai_rows[row] = {
            "row": row,
            "message": message,
            "label": text,
            "bubble": bubble,
            "header": header,
            "more": more,
            "shown": False,
        }
        return row, text

    def _ai_message_rows(self):
        """The rows that show the messages, in the order of the conversation."""
        rows = []
        child = self.ai_log.get_first_child()
        while child is not None:
            if child is not self.ai_status_row:
                rows.append(child)
            child = child.get_next_sibling()
        return rows

    # -- editing a message ---------------------------------------------------- #
    def _ai_set_menu_shown(self, row, shown):
        """The way out of a message is only there while it is looked at."""
        parts = self.ai_rows.get(row)
        if parts is None:
            return
        parts["shown"] = bool(shown)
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

        cancel = Gtk.Button(icon_name="edit-undo-symbolic")
        cancel.set_tooltip_text("Leave the message as it was")
        cancel.add_css_class("ai-edit")
        cancel.set_focus_on_click(False)
        cancel.set_valign(Gtk.Align.CENTER)
        cancel.connect("clicked", lambda *_: self.on_ai_cancel_edit(row))

        save = Gtk.Button(icon_name="document-save-symbolic")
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

    def on_ai_save_message(self, row):
        """Keep what was written."""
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
        if message is not None:
            message["content"] = text
        self._ai_end_edit(row)
        self._set_ai_status(None)
        self.save_ai_chat()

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
        label.set_text(content)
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

    def _on_ai_edit_key_pressed(self, controller, keyval, keycode, state):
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
        """Take a message out of the conversation.

        The message is looked for by identity, so two messages that say the
        same thing are not confused with one another.
        """
        index = None
        for position, entry in enumerate(self.ai_chat):
            if entry is message:
                index = position
                break
        if index is None:
            return
        del self.ai_chat[index]
        rows = self._ai_message_rows()
        if 0 <= index < len(rows):
            row = rows[index]
            self.ai_log.remove(row)
            self.ai_rows.pop(row, None)
        self._ai_update_send_button()
        self.save_ai_chat()

    def _set_ai_status(self, text):
        """Show or hide the line that says the model is working."""
        if self.ai_status_row is not None:
            self.ai_log.remove(self.ai_status_row)
            self.ai_status_row = None
        if not text:
            return
        self._show_ai_messages()
        label = Gtk.Label(label=str(text))
        label.set_xalign(0.0)
        label.add_css_class("ai-note")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        box.set_margin_start(44)
        box.set_margin_top(4)
        box.append(label)

        row = Gtk.ListBoxRow()
        row.set_selectable(False)
        row.add_css_class("ai-row")
        row.set_child(box)
        self.ai_log.append(row)
        self.ai_status_row = row
        self._scroll_ai_to_end()

    def _scroll_ai_to_end(self, force=True):
        """Keep the newest message in sight.

        While an answer is being written the view follows it along, but not
        when the reader has scrolled back to look at something older.
        """
        scrolled = getattr(self, "ai_log_scrolled", None)
        if scrolled is None:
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

    # -- sending ------------------------------------------------------------- #
    def on_ai_send_clicked(self, button):
        """Send what is in the composer, or stop the answer being written."""
        if self.ai_busy:
            self.on_ai_stop_clicked(button)
            return
        buf = self.ai_input.get_buffer()
        text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True).strip()
        if not text:
            return

        buf.set_text("")
        stamp = self._ai_now()
        message = {"role": "user", "content": text, "time": stamp}
        self.ai_chat.append(message)
        self._add_ai_message("user", text, stamp, message=message)
        self.save_ai_chat()
        self._ai_send_request()

    def on_ai_stop_clicked(self, button):
        """Stop the answer that is being written."""
        if not self.ai_busy:
            return
        self.ai_cancel.set()
        self._set_ai_status("Stopping…")

    def _ai_update_send_button(self):
        """The button sends the message, or stops the answer being written."""
        button = getattr(self, "ai_send_btn", None)
        if button is not None:
            if self.ai_busy:
                button.set_icon_name("media-playback-stop-symbolic")
                button.set_tooltip_text("Stop the answer")
                button.remove_css_class("suggested-action")
                button.add_css_class("destructive-action")
            else:
                button.set_icon_name(self._ai_send_icon())
                button.set_tooltip_text("Send")
                button.remove_css_class("destructive-action")
                button.add_css_class("suggested-action")
        clear = getattr(self, "ai_clear_btn", None)
        if clear is not None:
            # Clearing while the model is writing would lose the answer, and
            # there is nothing to clear when the conversation is empty.
            clear.set_sensitive(not self.ai_busy and bool(self.ai_chat))
        for parts in getattr(self, "ai_rows", {}).values():
            button = parts.get("more")
            if button is not None:
                # A message cannot be written again while the model is
                # writing an answer of its own.
                button.set_sensitive(
                    bool(parts.get("shown")) and not self.ai_busy)

    def _ai_now(self):
        """The time of the day, as a short stamp beside a message."""
        import time
        return time.strftime("%H:%M")

    def _ai_send_request(self):
        """Ask the model, off the main loop, and show the answer as it comes."""
        from webstudio import ai as ai_module

        config = dict(getattr(self, "ai_config", None) or {})

        self.ai_busy = True
        self.ai_cancel.clear()
        self._ai_update_send_button()
        self._set_ai_status("Waiting for the model…")

        prompt = ai_module.build_chat_prompt(self.ai_chat)

        # The answer is a message of the conversation from the start, so that
        # it can be taken back while the model is still writing it.
        message = {"role": "assistant", "content": "", "time": self._ai_now()}
        self.ai_chat.append(message)
        row, label = self._add_ai_message(
            "assistant", "", message["time"], message=message)

        def on_chunk(piece, whole):
            GLib.idle_add(self._ai_show_text, message, label, whole)

        def work():
            error = None
            try:
                answer = ai_module.stream_prompt(
                    config, prompt,
                    on_chunk=on_chunk,
                    should_stop=self.ai_cancel.is_set)
            except Exception as exc:
                answer, error = "", str(exc)
            stopped = self.ai_cancel.is_set()
            GLib.idle_add(self._ai_finish, answer, error, message, label,
                          stopped)

        threading.Thread(target=work, daemon=True).start()

    def _ai_show_text(self, message, label, text):
        """Show what the model has written so far."""
        message["content"] = text
        if label is not None:
            label.set_label(text)
            bubble = label.get_parent()
            if bubble is not None:
                # The bubble appears with the first words.
                bubble.remove_css_class("ai-bubble-empty")
        self._scroll_ai_to_end(force=False)
        return False

    def _ai_finish(self, answer, error, message, label, stopped):
        """Show what the model answered."""
        self.ai_busy = False
        self.ai_cancel.clear()
        self._ai_update_send_button()
        self._set_ai_status(None)

        if error:
            # Nothing was written, so the message goes away again and the
            # reason it failed is said instead.  It is a note and not a
            # message: it is not part of the conversation.
            self._ai_forget_message(message)
            self._set_ai_status(f"The model could not be reached: {error}")
            self.save_ai_chat()
            return False

        if any(entry is message for entry in self.ai_chat):
            self._ai_show_text(message, label, answer)
        if stopped:
            self._set_ai_status("The answer was stopped.")
        self.save_ai_chat()
        return False

    def _ai_forget_message(self, message):
        """Take a message out of the conversation and off the screen."""
        for index, entry in enumerate(self.ai_chat):
            if entry is message:
                del self.ai_chat[index]
                rows = self._ai_message_rows()
                if 0 <= index < len(rows):
                    row = rows[index]
                    self.ai_log.remove(row)
                    self.ai_rows.pop(row, None)
                return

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
        dialog.present(self.ai_chat_window)

    def _on_ai_clear_response(self, dialog, response):
        """Do what the answer to the question says."""
        if getattr(self, "ai_clear_dialog", None) is dialog:
            self.ai_clear_dialog = None
        if response != "clear":
            return
        self.ai_chat = []
        self.render_ai_chat()
        self.save_ai_chat()

    # -- the composer -------------------------------------------------------- #
    def _on_ai_input_changed(self, buffer):
        """The hint disappears as soon as something is written."""
        hint = getattr(self, "ai_input_hint", None)
        if hint is not None:
            hint.set_visible(buffer.get_char_count() == 0)

    def _on_ai_input_key_pressed(self, controller, keyval, keycode, state):
        """Enter sends the message, Shift+Enter writes a new line."""
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if state & Gdk.ModifierType.SHIFT_MASK:
                return False
            # While the model is writing, Enter does nothing: only the stop
            # button ends the answer.
            if not self.ai_busy:
                self.on_ai_send_clicked(self.ai_send_btn)
            return True
        return False

    # -- the project --------------------------------------------------------- #
    def save_ai_chat(self):
        """Write the conversation into the project file."""
        try:
            self.save_app_state()
        except Exception as exc:
            print(f"Could not save the AI conversation: {exc}")

    def set_ai_chat(self, messages):
        """Take on the conversation of a project."""
        self.ai_chat = list(messages or [])
        self.render_ai_chat()
