# -*- coding: utf-8 -*-
"""Tool cards, approvals and question widgets inside messages."""

import json

from gi.repository import Gtk, Adw, Pango

from webstudio.secrets import redact_text, redact_value
from webstudio.ui.a11y import describe_icon_controls


# A result this short opens by itself.  A longer one stays closed: laying out
# a long wrapped label for every tool call made a long conversation slow to
# open, resize and scroll.
AUTO_EXPAND_CHARS = 240


class AIToolsMixin:
    """Builds tool result cards and their status labels."""

    def _add_ai_tool_message(self, message):
        """Add one tool call and the project's response.

        The call is shown as an AI message, because the model asked for it.
        The response keeps the Tool character, so a project change is never
        mistaken for a normal answer.  Both blocks live in one read-only row,
        which keeps the conversation's one-message-one-row mapping intact.
        """
        log = getattr(self, "ai_log", None)
        if log is None or not self._ai_chat_ready():
            return None
        self._show_ai_messages()

        row = Gtk.ListBoxRow()
        row.set_selectable(False)
        row.add_css_class("ai-row")
        row.add_css_class("ai-tool-row")

        group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        parts = {}
        group.append(self._build_ai_tool_call(message, parts))
        response = self._build_ai_tool_response(message, parts)
        if str(message.get("name") or "") == "thought":
            # A thought is a single note; a "Done" result card would only
            # repeat it.
            response.set_visible(False)
        group.append(response)
        row.set_child(group)

        describe_icon_controls(row)
        self._ai_append_row(row)
        self._ai_keep_status_last()
        self.ai_rows[row] = {
            "kind": "tool",
            "row": row,
            "message": message,
            **parts,
        }
        self._ai_update_tool_message(message)
        self._ai_scroll_soon()
        return row

    def _ai_tool_body(self, role, message, display_name=None):
        """The avatar, header, and column shared by a call and a response."""
        from webstudio.ai.labels import avatar_text, sender_name

        avatar = Adw.Avatar(size=28)
        # A stable text seed keeps the avatar colour the same on every render
        # even though a tool response draws an icon instead of initials.
        avatar.set_text(avatar_text(role, message))
        avatar.set_icon_name(self._ai_avatar_icon(role))
        avatar.set_show_initials(False)
        avatar.set_valign(Gtk.Align.START)

        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        column.set_hexpand(True)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        name = Gtk.Label(
            label=display_name or sender_name(role, message))
        name.add_css_class("heading")
        name.add_css_class("accent")
        name.set_xalign(0.0)
        stamp = Gtk.Label(label=str(message.get("time") or ""))
        stamp.add_css_class("ai-time")
        stamp.set_halign(Gtk.Align.START)
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        header.append(name)
        header.append(stamp)
        header.append(spacer)
        column.append(header)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        body.set_margin_start(16)
        body.set_margin_end(16)
        body.set_margin_top(6)
        body.set_margin_bottom(6)
        body.append(avatar)
        body.append(column)
        return body, column

    def _ai_tool_card(self, message, status=None, show_name=True,
                      with_top=True):
        """The framed heading shared by a tool call and its response."""
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add_css_class("ai-tool-card")
        card.set_hexpand(True)

        if with_top:
            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            icon = Gtk.Image.new_from_icon_name(self._ai_avatar_icon("tool"))
            icon.set_pixel_size(16)
            icon.add_css_class("ai-tool-icon")
            top.append(icon)
            if show_name:
                # The response header already names the tool, so repeating it
                # inside the result bubble would be noise.
                tool_name = Gtk.Label(label=str(message.get("name") or "tool"))
                tool_name.add_css_class("ai-tool-name")
                tool_name.set_xalign(0.0)
                tool_name.set_max_width_chars(28)
                tool_name.set_ellipsize(Pango.EllipsizeMode.END)
                top.append(tool_name)
            spacer = Gtk.Box()
            spacer.set_hexpand(True)
            top.append(spacer)
            if status is not None:
                top.append(status)
            card.append(top)
        return card

    @staticmethod
    def _ai_tool_detail(message):
        """The exact request, not just the short summary of the call."""
        detail = redact_text(str(message.get("detail") or "")).strip()
        if detail:
            return detail
        if str(message.get("name") or "") == "ask_user":
            # The question is already the summary; the choices have their
            # own buttons.  Showing the raw JSON here would only add noise.
            return ""
        if str(message.get("name") or "") == "thought":
            # The thought itself is the card; the JSON would be noise.
            return ""
        if str(message.get("name") or "").startswith("browser"):
            # Browser cards already name the tab, selector and element in
            # their summary/detail; the raw argument object adds nothing.
            return ""
        arguments = message.get("arguments")
        if isinstance(arguments, dict) and arguments:
            return redact_text(json.dumps(
                redact_value(arguments), ensure_ascii=False, sort_keys=True))
        return ""

    def _build_ai_tool_call(self, message, parts):
        """Build the AI message that asks for a tool call."""
        body, column = self._ai_tool_body("assistant", message)
        card = self._ai_tool_card(message)

        # Keep the card tied to the chat window.  GTK measures WORD_CHAR
        # labels at their full line width, which would stretch the window to
        # fit a long command or result.  Prose wraps on word boundaries and
        # command/result text breaks at any character.
        summary = Gtk.Label(label=redact_text(self._ai_tool_summary(message)))
        summary.set_xalign(0.0)
        summary.set_wrap(True)
        summary.set_wrap_mode(Gtk.WrapMode.WORD)
        summary.set_max_width_chars(40)
        summary.set_hexpand(True)
        summary.add_css_class("ai-tool-summary")
        card.append(summary)

        detail_text = redact_text(self._ai_tool_detail(message))
        detail = Gtk.Label(label=detail_text)
        detail.set_xalign(0.0)
        detail.set_wrap(True)
        detail.set_wrap_mode(Gtk.WrapMode.CHAR)
        detail.set_max_width_chars(40)
        detail.set_hexpand(True)
        detail.set_selectable(True)
        detail.add_css_class("ai-tool-detail")
        # The exact request is long JSON and a wrapped label of that size costs
        # milliseconds to lay out, for every call in the conversation.  Behind
        # a closed expander it is only laid out for the calls that are opened.
        detail_box = Gtk.Expander(label="Request")
        detail_box.set_hexpand(True)
        detail_box.add_css_class("ai-tool-result-box")
        detail_box.set_child(detail)
        detail_box.set_visible(bool(detail_text))
        card.append(detail_box)

        warning_text = redact_text(str(message.get("warning") or ""))
        warning = Gtk.Label(label=warning_text)
        warning.set_xalign(0.0)
        warning.set_wrap(True)
        warning.set_wrap_mode(Gtk.WrapMode.WORD)
        warning.set_max_width_chars(40)
        warning.set_hexpand(True)
        warning.add_css_class("ai-tool-warning")
        warning.set_visible(bool(warning_text.strip()))
        card.append(warning)

        column.append(card)
        parts.update({
            "summary": summary,
            "detail": detail,
            "detail_box": detail_box,
            "warning": warning,
            "card": card,
        })
        self._ai_build_tool_interaction(message, parts)
        return body

    def _ai_interaction_kind(self, message):
        """How a tool card asks for something: approval, answer, or nothing."""
        if isinstance(message.get("gate"), dict):
            return "gate"
        name = str(message.get("name") or "")
        if name == "ask_user":
            return "question"
        if name == "thought":
            return "thought"
        return "approval"

    def _ai_gate_signature(self, message):
        gate = message.get("gate")
        if not isinstance(gate, dict):
            return None
        return (gate.get("reason"), tuple(gate.get("choices") or []),
                gate.get("question"))

    def _ai_build_tool_interaction(self, message, parts):
        """Build or replace the buttons or answer box under a tool card."""
        card = parts.get("card")
        if card is None:
            return
        for key in ("actions", "answer_box"):
            widget = parts.get(key)
            if widget is not None and widget.get_parent() is card:
                card.remove(widget)
        card.remove_css_class("ai-tool-question")
        card.remove_css_class("ai-tool-thought")

        kind = self._ai_interaction_kind(message)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        actions.set_halign(Gtk.Align.END)
        actions.add_css_class("ai-tool-actions")
        answer_box = None
        deny = allow = always = None
        if kind in ("question", "gate"):
            card.add_css_class("ai-tool-question")
            answer_box = self._build_ai_question_answers(message)
            card.append(answer_box)
        elif kind == "thought":
            card.add_css_class("ai-tool-thought")
        else:
            deny = Gtk.Button(label="Deny")
            deny.add_css_class("flat")
            deny.set_tooltip_text("Do not run this tool call")
            deny.connect(
                "clicked", lambda *_: self._ai_choose_approval(message, "deny"))
            allow = Gtk.Button(label="Allow once")
            allow.add_css_class("suggested-action")
            allow.set_tooltip_text("Run this tool call once")
            allow.connect(
                "clicked", lambda *_: self._ai_choose_approval(message, "allow"))
            always = Gtk.Button(label="Always allow")
            always.add_css_class("flat")
            if str(message.get("name") or "") == "test_run":
                always.set_label("Always allow runs")
                always.set_tooltip_text(
                    "Always allow AI test runs in this conversation. This "
                    "is not saved with the project.")
            else:
                always.set_tooltip_text(
                    "Always allow project changes and browser actions in this "
                    "conversation. This is not saved with the project.")
            always.connect(
                "clicked", lambda *_: self._ai_choose_approval(message, "always"))
            actions.append(deny)
            actions.append(allow)
            actions.append(always)
            card.append(actions)
        parts.update({
            "actions": actions,
            "answer_box": answer_box,
            "deny": deny,
            "allow": allow,
            "always": always,
            "interaction": kind,
            "gate_signature": self._ai_gate_signature(message),
        })

    def _build_ai_question_answers(self, message):
        """Choices and a custom-answer field for an ask_user call."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.add_css_class("ai-tool-answer")
        choices = self._ai_question_choices(message)

        if choices:
            hint = Gtk.Label(
                label="Choose one, or type your own answer:")
            hint.set_xalign(0.0)
            hint.set_wrap(True)
            hint.set_wrap_mode(Gtk.WrapMode.WORD)
            hint.add_css_class("ai-tool-answer-hint")
            box.append(hint)
            for choice in choices:
                button = Gtk.Button()
                button.add_css_class("flat")
                button.add_css_class("ai-tool-choice")
                label = Gtk.Label(label=choice)
                label.set_xalign(0.0)
                label.set_wrap(True)
                label.set_wrap_mode(Gtk.WrapMode.WORD)
                label.set_max_width_chars(40)
                button.set_child(label)
                button.connect(
                    "clicked",
                    lambda *_, value=choice: self._ai_choose_answer(
                        message, value))
                box.append(button)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        entry = Gtk.Entry()
        entry.set_hexpand(True)
        entry.set_placeholder_text(
            "Or type your own answer…" if choices else "Type your answer…")
        answer = Gtk.Button(label="Answer")
        answer.add_css_class("suggested-action")
        answer.set_sensitive(False)

        def submit(*_args):
            text = entry.get_text().strip()
            if text:
                self._ai_choose_answer(message, text)

        entry.connect(
            "changed",
            lambda widget: answer.set_sensitive(
                bool(widget.get_text().strip())))
        entry.connect("activate", submit)
        answer.connect("clicked", submit)
        row.append(entry)
        row.append(answer)
        box.append(row)

        cancel = Gtk.Button(label="Stop")
        cancel.add_css_class("flat")
        cancel.set_tooltip_text(
            "Stop the AI without answering. It will not guess.")
        cancel.connect(
            "clicked",
            lambda *_: self._ai_choose_answer(message, None, cancel=True))
        box.append(cancel)
        return box

    def _build_ai_tool_response(self, message, parts):
        """Build the Tool message that carries the project's response."""
        body, column = self._ai_tool_body("tool", message)
        status = Gtk.Label()
        status.add_css_class("ai-tool-status")
        status.set_halign(Gtk.Align.END)
        card = self._ai_tool_card(
            message, show_name=False, with_top=False)

        result = Gtk.Label(label=redact_text(str(message.get("content") or "")))
        result.set_xalign(0.0)
        result.set_wrap(True)
        result.set_wrap_mode(Gtk.WrapMode.CHAR)
        result.set_max_width_chars(40)
        result.set_hexpand(True)
        result.set_selectable(True)
        result.add_css_class("ai-tool-result")

        result_header = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        result_header.set_hexpand(True)
        result_title = Gtk.Label(label="Result")
        result_title.set_xalign(0.0)
        result_header.append(result_title)
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        result_header.append(spacer)
        result_header.append(status)

        result_expander = Gtk.Expander()
        result_expander.set_hexpand(True)
        result_expander.set_label_widget(result_header)
        result_expander.set_child(result)
        result_expander.add_css_class("ai-tool-result-box")
        card.append(result_expander)

        column.append(card)
        parts.update({
            "status": status,
            "result": result,
            "result_expander": result_expander,
        })
        return body

    @staticmethod
    def _ai_question_choices(message):
        gate = message.get("gate")
        if isinstance(gate, dict) and isinstance(gate.get("choices"), list):
            return [redact_text(str(item)).strip() for item in gate["choices"]
                    if str(item).strip()]
        arguments = message.get("arguments")
        if not isinstance(arguments, dict):
            return []
        choices = arguments.get("choices")
        if not isinstance(choices, list):
            return []
        result = []
        for item in choices:
            if item is None or isinstance(item, (dict, list)):
                continue
            choice = redact_text(str(item)).strip()
            if choice and choice not in result:
                result.append(choice)
        return result

    @staticmethod
    def _ai_tool_summary(message):
        """The one-line description of a tool call."""
        summary = redact_text(str(message.get("summary") or "")).strip()
        if summary:
            return summary
        name = str(message.get("name") or "tool").strip() or "tool"
        arguments = message.get("arguments")
        if not isinstance(arguments, dict):
            arguments = {}
        arguments = redact_value(arguments)
        if name == "ask_user":
            return (str(arguments.get("question") or "").strip()
                    or "Ask the user")
        if name == "run_command":
            commands = arguments.get("commands")
            if not isinstance(commands, list):
                raw_command = arguments.get("command")
                commands = raw_command if isinstance(raw_command, list) else None
            if isinstance(commands, list) and commands:
                count = len(commands)
                return f"Run {count} command" + ("s" if count != 1 else "")
            command = str(arguments.get("command") or "").strip()
            return command or "Run a command"
        if name == "get_action":
            return f"Action {arguments.get('id') or ''}".strip()
        if name == "get_subflow":
            reference = (arguments.get("id") or arguments.get("name")
                         or arguments.get("subflow") or "")
            return f"Subflow {reference}".strip()
        if name == "get_variable":
            path = arguments.get("path") or arguments.get("name") or ""
            return f"Variable {path}".strip()
        if name == "get_action_catalog":
            action_name = str(arguments.get("name") or "").strip()
            return (f"Action schema {action_name}" if action_name
                    else "Action catalog")
        if name == "get_command_help":
            command_id = str(arguments.get("id") or "").strip()
            action_ref = str(arguments.get("action") or "").strip()
            summary = f"Command help {command_id}" if command_id else "Command help"
            if action_ref:
                summary += f" for {action_ref}"
            return summary
        return name

    @classmethod
    def _ai_tool_status_text(cls, status):
        status = str(status or "").strip().lower()
        return cls.AI_TOOL_STATUS.get(
            status, status.replace("_", " ").title() or "Tool")

    @classmethod
    def _ai_style_tool_status(cls, label, status):
        for name in cls.AI_TOOL_STATUS:
            label.remove_css_class(f"ai-tool-status-{name}")
        label.add_css_class(f"ai-tool-status-{status or 'done'}")

    def _ai_update_tool_message(self, message):
        """Bring a tool row up to date after its status or result changed."""
        if not self._ai_chat_ready():
            return
        parts = self._ai_row_for_message(message)
        if parts is None or parts.get("kind") != "tool":
            return
        status = str(message.get("status") or "done").strip().lower()
        status_label = parts["status"]
        status_label.set_label(self._ai_tool_status_text(status))
        self._ai_style_tool_status(status_label, status)

        content = redact_text(str(message.get("content") or ""))
        result = parts["result"]
        result.set_label(content)
        expander = parts["result_expander"]
        # The status now lives on the Result row.  Keep that row for a
        # running or blocked call even before it has produced any output.
        expander.set_visible(bool(content.strip()) or status != "done")
        if content.strip() and (status in ("error", "denied")
                                or len(content) <= AUTO_EXPAND_CHARS):
            expander.set_expanded(True)
        kind = self._ai_interaction_kind(message)
        signature = self._ai_gate_signature(message)
        if (parts.get("interaction") != kind
                or (kind == "gate"
                    and parts.get("gate_signature") != signature)):
            # The card changed from approval to a tab/browser gate (or the
            # other way around), so its buttons must change with it.
            self._ai_build_tool_interaction(message, parts)
        parts["actions"].set_visible(status == "awaiting_approval")
        answer_box = parts.get("answer_box")
        if answer_box is not None:
            answer_box.set_visible(status == "awaiting_answer")
        parts["summary"].set_label(redact_text(self._ai_tool_summary(message)))
        detail = redact_text(self._ai_tool_detail(message))
        parts["detail"].set_label(detail)
        parts["detail_box"].set_visible(bool(detail))
        warning = redact_text(str(message.get("warning") or ""))
        parts["warning"].set_label(warning)
        parts["warning"].set_visible(bool(warning.strip()))
        schedule = getattr(self, "_ai_schedule_context_meter", None)
        if callable(schedule):
            schedule()

    def _ai_make_tool_message(self, call_id, name, arguments, status,
                              content="", prepared=None, extra_content=None):
        """The saved conversation entry for one tool call."""
        message = {
            "role": "tool",
            "name": name or "tool",
            "arguments": redact_value(
                arguments if isinstance(arguments, dict) else {}),
            "content": redact_text(str(content or "")),
            "status": status,
            "time": self._ai_now(),
        }
        if call_id:
            message["id"] = call_id
        if isinstance(extra_content, dict) and extra_content:
            message["extra_content"] = extra_content
        if isinstance(prepared, dict):
            summary = redact_text(
                str(prepared.get("summary") or "")).strip()
            if summary:
                message["summary"] = summary
            detail = redact_text(
                str(prepared.get("detail") or "")).strip()
            if detail:
                message["detail"] = detail
            warning = redact_text(
                str(prepared.get("warning") or "")).strip()
            if warning:
                message["warning"] = warning
            gate = prepared.get("gate")
            if isinstance(gate, dict):
                message["gate"] = gate
            elif prepared.get("kind") == "browser_gate":
                message["gate"] = {
                    "reason": prepared.get("reason"),
                    "choices": prepared.get("choices") or [],
                    "question": prepared.get("question") or summary,
                }
            if prepared.get("kind") == "browser_gate":
                question = str(prepared.get("question") or "").strip()
                if question:
                    message["summary"] = redact_text(question)
        return message

    def _ai_add_tool_message_to_chat(self, message):
        """Put a tool entry into the saved conversation and show it."""
        if any(entry is message for entry in self.ai_chat):
            return
        self.ai_chat.append(message)
        self._add_ai_tool_message(message)
        self.save_ai_chat()

    def _ai_owns_message(self, message):
        return any(
            entry is message
            for entry in (getattr(self, "ai_chat", None) or []))

    def _ai_set_tool_status(self, message, status, content=None):
        """Change a tool entry and redraw its row."""
        if message is None or not self._ai_owns_message(message):
            return
        message["status"] = status
        if content is not None:
            message["content"] = redact_text(str(content))
        self._ai_update_tool_message(message)
        if status == "awaiting_answer":
            self._ai_set_run_status("question")
        elif status == "awaiting_approval":
            self._ai_set_run_status("approval")
        elif status in ("pending", "running"):
            self._ai_set_run_status("tools")
        if status in ("awaiting_answer", "awaiting_approval",
                      "pending", "running"):
            self._ai_show_run_status()
        self._ai_checkpoint(force=True)
