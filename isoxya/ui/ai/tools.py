# -*- coding: utf-8 -*-
"""Tool bubbles, approvals and question widgets inside messages."""

import json

from gi.repository import Gtk, Adw

from isoxya.secrets import redact_text, redact_value
from isoxya.ui.a11y import describe_icon_controls


# Tools whose call is a note for the user rather than an implementation
# detail.  They keep the AI identity and stay open, so the question or thought
# is readable without another click.
READABLE_TOOL_NAMES = frozenset({"thought", "ask_user"})

# Read-only calls that can share one bubble when the model makes several of
# them in the same reply.  Calls that can ask for approval or an answer stay
# separate, so a prompt is never buried inside a fold.
GROUPABLE_TOOL_NAMES = frozenset({"help", "inspect", "project", "run_log"})


class AIToolsMixin:
    """Builds tool result cards and their status labels."""

    def _add_ai_tool_message(self, message):
        """Add one tool call and the project's response as one card.

        Implementation tools keep their own name and avatar, and open only
        when the user asks for the request and result.  Notes meant for the
        user (a thought or a question) keep the AI identity and stay open.

        Several read-only calls of the same tool in one model reply share a
        bubble: the reply is one turn, so four inspections are one card with
        four entries instead of four cards.
        """
        log = getattr(self, "ai_log", None)
        if log is None or not self._ai_chat_ready():
            return None
        self._show_ai_messages()
        if not hasattr(self, "ai_tool_parts"):
            self.ai_tool_parts = {}
        if not hasattr(self, "ai_batch_rows"):
            self.ai_batch_rows = {}

        existing = self._ai_tool_parts_for(message)
        if existing is not None:
            self._ai_update_tool_message(message)
            group = existing.get("batch_parts")
            return group.get("row") if group is not None else None

        batch = self._ai_tool_batch_key(message)
        if getattr(self, "_ai_staging", None) is not None:
            # Older rows are built one at a time from newest to oldest.  A
            # grouped bubble appended now would reorder the batch, so let the
            # page boundary fall back to ordinary cards.
            batch = ""
        if batch:
            group = self.ai_batch_rows.get(batch)
            if (group is not None
                    and group.get("row") in self.ai_rows
                    and group["row"].get_parent() is not None):
                self._ai_add_batch_entry(group, message)
                self._ai_update_tool_message(message)
                self._ai_scroll_soon()
                return group["row"]

        row = Gtk.ListBoxRow()
        row.set_selectable(False)
        row.add_css_class("ai-row")
        row.add_css_class("ai-tool-row")

        group_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        parts = {}
        if batch:
            group_box.append(self._build_ai_batch_tool(message, parts))
        elif self._ai_tool_is_readable(message):
            group_box.append(self._build_ai_readable_tool(message, parts))
        else:
            group_box.append(self._build_ai_collapsed_tool(message, parts))
        row.set_child(group_box)

        describe_icon_controls(row)
        self._ai_append_row(row)
        self._ai_keep_status_last()
        self.ai_rows[row] = {
            "kind": "tool_batch" if batch else "tool",
            "row": row,
            "message": message,
            **parts,
        }
        if batch:
            self.ai_batch_rows[batch] = self.ai_rows[row]
            self._ai_add_batch_entry(self.ai_rows[row], message)
        self._ai_update_tool_message(message)
        self._ai_scroll_soon()
        return row

    @staticmethod
    def _ai_tool_is_readable(message):
        """Whether this tool is a note the user is meant to read."""
        return (str((message or {}).get("name") or "").strip()
                in READABLE_TOOL_NAMES)

    @staticmethod
    def _ai_tool_message_key(message):
        """A key for the parts that draw one tool call.

        The batch is part of the key because providers may reuse a call id in
        a later run; the same id in a different batch is a different call.
        """
        call_id = str((message or {}).get("id") or "").strip()
        if not call_id:
            return id(message)
        batch = str((message or {}).get("batch") or "").strip()
        return batch, call_id

    def _ai_tool_parts_for(self, message):
        """The sub-card parts for a grouped tool call, if it has any."""
        return getattr(self, "ai_tool_parts", {}).get(
            self._ai_tool_message_key(message))

    def _ai_tool_batch_key(self, message):
        """The batch whose read-only calls should share one bubble.

        Only calls that cannot ask for an approval or an answer are grouped.
        A single call in a batch keeps the ordinary card, so the extra
        container is only used when it actually saves a bubble.
        """
        name = str((message or {}).get("name") or "").strip()
        batch = str((message or {}).get("batch") or "").strip()
        if not batch or name not in GROUPABLE_TOOL_NAMES:
            return ""
        count = sum(
            1 for entry in (getattr(self, "ai_chat", None) or [])
            if str(entry.get("role") or "") == "tool"
            and str(entry.get("batch") or "").strip() == batch
            and str(entry.get("name") or "").strip() == name)
        return batch if count > 1 else ""

    def _ai_add_batch_entry(self, group, message):
        """Append one call to a shared bubble and remember its widgets."""
        parts = {}
        entry = self._build_ai_batch_entry(message, parts)
        group["sub_box"].append(entry)
        group["messages"].append(message)
        parts["batch_parts"] = group
        self.ai_tool_parts[self._ai_tool_message_key(message)] = parts
        return parts

    @staticmethod
    def _ai_new_tool_status():
        """A label that follows the tool's queued/running/done state."""
        status = Gtk.Label()
        status.add_css_class("ai-tool-status")
        status.set_halign(Gtk.Align.END)
        status.set_valign(Gtk.Align.CENTER)
        return status

    def _ai_tool_body(self, role, message, display_name=None, status=None):
        """The avatar, header, and column shared by every tool card."""
        from isoxya.ai.labels import avatar_text, sender_name

        avatar = Adw.Avatar(size=28)
        # A stable text seed keeps the avatar colour the same on every render
        # even though a tool draws an icon instead of initials.
        avatar.set_text(avatar_text(role, message))
        avatar.set_icon_name(self._ai_avatar_icon(role))
        avatar.set_show_initials(False)
        avatar.set_valign(Gtk.Align.START)

        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        column.set_hexpand(True)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        header.set_hexpand(True)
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
        if status is not None:
            header.append(status)
        column.append(header)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        body.set_hexpand(True)
        body.set_margin_start(16)
        body.set_margin_end(16)
        body.set_margin_top(6)
        body.set_margin_bottom(6)
        body.append(avatar)
        body.append(column)
        return body, column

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

    @staticmethod
    def _ai_tool_label(text, css_class, wrap_mode=Gtk.WrapMode.WORD,
                       selectable=False):
        """A wrapped label that cannot stretch the AI panel sideways."""
        label = Gtk.Label(label=redact_text(str(text or "")))
        label.set_xalign(0.0)
        label.set_wrap(True)
        label.set_wrap_mode(wrap_mode)
        label.set_max_width_chars(40)
        label.set_hexpand(True)
        label.set_selectable(selectable)
        label.add_css_class(css_class)
        return label

    @staticmethod
    def _ai_tool_section_title(title):
        label = Gtk.Label(label=title)
        label.set_xalign(0.0)
        label.add_css_class("ai-tool-section-title")
        return label

    def _build_ai_collapsed_tool(self, message, parts):
        """One collapsed message bubble, opening to request and result."""
        status = self._ai_new_tool_status()
        identity, column = self._ai_tool_body(
            "tool", message, status=status)

        # Keep the bubble tied to the chat window.  GTK measures WORD_CHAR
        # labels at their full line width, which would stretch the window to
        # fit a long command or result.  Prose wraps on word boundaries and
        # command/result text breaks at any character.
        summary = self._ai_tool_label(
            self._ai_tool_summary(message), "ai-tool-summary")

        bubble = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        bubble.add_css_class("ai-bubble")
        bubble.add_css_class("ai-bubble-theirs")
        bubble.add_css_class("ai-tool-bubble")

        expander = Gtk.Expander()
        expander.set_expanded(False)
        expander.set_hexpand(True)
        expander.set_label_widget(summary)

        details = self._ai_build_tool_details(message, parts, bubble)
        expander.set_child(details)
        bubble.append(expander)
        column.append(bubble)
        parts.update({
            "summary": summary,
            "status": status,
            "card": bubble,
            "body": details,
            "expander": expander,
            "hide_result": False,
        })
        return identity

    def _ai_build_tool_details(self, message, parts, card):
        """The request, result and warning fold inside a tool bubble."""
        details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        details.set_margin_top(6)
        details.add_css_class("ai-tool-body")

        detail_text = self._ai_tool_detail(message)
        detail = self._ai_tool_label(
            detail_text, "ai-tool-detail", wrap_mode=Gtk.WrapMode.CHAR,
            selectable=True)
        detail_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        detail_box.add_css_class("ai-tool-section")
        detail_box.append(self._ai_tool_section_title("Request"))
        detail_box.append(detail)
        detail_box.set_visible(bool(detail_text.strip()))
        details.append(detail_box)

        result_title = Gtk.Label(label="Result")
        result_title.set_xalign(0.0)
        result_title.add_css_class("ai-tool-section-title")
        result = self._ai_tool_label(
            str(message.get("content") or ""), "ai-tool-result",
            wrap_mode=Gtk.WrapMode.CHAR, selectable=True)
        result_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        result_box.add_css_class("ai-tool-section")
        result_box.append(result_title)
        result_box.append(result)
        result_box.set_visible(bool(str(message.get("content") or "").strip()))
        details.append(result_box)

        warning_text = redact_text(str(message.get("warning") or ""))
        warning = self._ai_tool_label(
            warning_text, "ai-tool-warning")
        warning.set_visible(bool(warning_text.strip()))
        details.append(warning)

        interaction_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=6)
        interaction_box.add_css_class("ai-tool-interaction")
        details.append(interaction_box)

        parts.update({
            "detail": detail,
            "detail_box": detail_box,
            "result": result,
            "result_box": result_box,
            "warning": warning,
            "card": card,
            "body": details,
            "interaction_box": interaction_box,
            "hide_result": False,
        })
        self._ai_build_tool_interaction(message, parts)
        return details

    def _build_ai_batch_entry(self, message, parts):
        """One compact, expandable call inside a shared bubble."""
        status = self._ai_new_tool_status()
        summary = self._ai_tool_label(
            self._ai_tool_summary(message), "ai-tool-summary")
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        header.set_hexpand(True)
        header.append(summary)
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        header.append(spacer)
        header.append(status)

        entry = Gtk.Expander()
        entry.add_css_class("ai-tool-batch-entry")
        entry.set_expanded(False)
        entry.set_hexpand(True)
        entry.set_label_widget(header)
        details = self._ai_build_tool_details(message, parts, entry)
        entry.set_child(details)
        parts.update({
            "kind": "tool",
            "summary": summary,
            "status": status,
            "card": entry,
            "body": details,
            "expander": entry,
            "hide_result": False,
        })
        return entry

    def _build_ai_batch_tool(self, message, parts):
        """One header and avatar for a group of read-only calls."""
        status = self._ai_new_tool_status()
        identity, column = self._ai_tool_body(
            "tool", message, status=status)
        bubble = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        bubble.add_css_class("ai-bubble")
        bubble.add_css_class("ai-bubble-theirs")
        bubble.add_css_class("ai-tool-bubble")
        bubble.add_css_class("ai-tool-batch")
        entries = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        entries.add_css_class("ai-tool-batch-entries")
        bubble.append(entries)
        column.append(bubble)
        parts.update({
            "status": status,
            "card": bubble,
            "body": entries,
            "sub_box": entries,
            "messages": [],
            "expander": None,
            "summary": None,
            "hide_result": True,
        })
        return identity

    def _build_ai_readable_tool(self, message, parts):
        """A thought or question, shown with the AI identity and kept open."""
        name = str(message.get("name") or "").strip()
        status = self._ai_new_tool_status()
        status.set_visible(name != "thought")
        body, column = self._ai_tool_body(
            "assistant", message, status=status)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add_css_class("ai-bubble")
        card.add_css_class("ai-bubble-theirs")
        card.add_css_class("ai-tool-readable")
        if name == "thought":
            card.add_css_class("ai-tool-thought")

        summary = self._ai_tool_label(
            self._ai_tool_summary(message), "ai-tool-summary")
        if name == "thought":
            summary.add_css_class("ai-tool-thought-text")
        card.append(summary)

        warning_text = redact_text(str(message.get("warning") or ""))
        warning = self._ai_tool_label(warning_text, "ai-tool-warning")
        warning.set_visible(bool(warning_text.strip()))
        card.append(warning)

        result_title = Gtk.Label(
            label="Answer" if name == "ask_user" else "Result")
        result_title.set_xalign(0.0)
        result_title.add_css_class("ai-tool-section-title")
        result = self._ai_tool_label(
            str(message.get("content") or ""), "ai-tool-result",
            wrap_mode=Gtk.WrapMode.CHAR, selectable=True)
        result_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        result_box.add_css_class("ai-tool-section")
        result_box.append(result_title)
        result_box.append(result)
        result_box.set_visible(
            name != "thought"
            and bool(str(message.get("content") or "").strip()))
        card.append(result_box)

        interaction_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=6)
        interaction_box.add_css_class("ai-tool-interaction")
        card.append(interaction_box)
        column.append(card)

        parts.update({
            "summary": summary,
            "warning": warning,
            "result": result,
            "result_box": result_box,
            "status": status,
            "card": card,
            "body": card,
            "interaction_box": interaction_box,
            "expander": None,
            "hide_result": name == "thought",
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
        host = parts.get("interaction_box") or card
        for key in ("actions", "answer_box"):
            widget = parts.get(key)
            if widget is not None and widget.get_parent() is host:
                host.remove(widget)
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
            host.append(answer_box)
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
            always = Gtk.Button(label="Always allow this command")
            always.add_css_class("flat")
            if str(message.get("kind") or "") in ("run", "do"):
                always.set_label("Always allow these runs")
                always.set_tooltip_text(
                    "Always allow runs of this scope in this conversation. "
                    "This is not saved with the project.")
            else:
                always.set_tooltip_text(
                    "Always allow this command or browser action in this "
                    "conversation. This is not saved with the project.")
            always.connect(
                "clicked", lambda *_: self._ai_choose_approval(message, "always"))
            actions.append(deny)
            actions.append(allow)
            actions.append(always)
            host.append(actions)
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
        if name == "project":
            op = str(arguments.get("op") or "overview").strip().lower()
            query = str(arguments.get("query") or "").strip()
            return f"Search project for {query}" if op == "search" else (
                "Project overview")
        if name == "inspect":
            kind = str(arguments.get("kind") or "entry").strip().lower()
            reference = (
                arguments.get("id") or arguments.get("path")
                or arguments.get("name") or "")
            return f"Inspect {kind} {reference}".strip()
        if name == "help":
            command_id = str(arguments.get("id") or "").strip()
            action_ref = str(arguments.get("action") or "").strip()
            summary = f"Command help {command_id}" if command_id else (
                "Command help")
            if action_ref:
                summary += f" for {action_ref}"
            return summary
        if name == "run_log":
            return "Run log"
        if name == "browser_read":
            op = str(arguments.get("op") or "dom").strip().lower()
            return f"Read browser {op}"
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

    def _ai_update_tool_batch_status(self, group):
        """Show the state shared by every call in a grouped bubble."""
        if not group:
            return
        statuses = [
            str(message.get("status") or "done").strip().lower()
            for message in (group.get("messages") or [])
        ]
        status = "done"
        for candidate in ("awaiting_approval", "awaiting_answer", "running",
                          "pending", "error", "denied", "cancelled"):
            if candidate in statuses:
                status = candidate
                break
        label = group.get("status")
        if label is not None:
            label.set_label(self._ai_tool_status_text(status))
            self._ai_style_tool_status(label, status)

    def _ai_update_tool_message(self, message):
        """Bring a tool row up to date after its status or result changed."""
        if not self._ai_chat_ready():
            return
        parts = self._ai_row_for_message(message)
        if parts is None or parts.get("kind") != "tool":
            return
        status = str(message.get("status") or "done").strip().lower()
        status_label = parts.get("status")
        if status_label is not None:
            status_label.set_label(self._ai_tool_status_text(status))
            self._ai_style_tool_status(status_label, status)

        content = redact_text(str(message.get("content") or ""))
        result = parts.get("result")
        result_box = parts.get("result_box")
        if result is not None:
            result.set_label(content)
        if result_box is not None:
            result_box.set_visible(
                not parts.get("hide_result", False)
                and bool(content.strip()))
        expander = parts.get("expander")
        if (expander is not None
                and status in ("awaiting_approval", "awaiting_answer")):
            # The user has to act before the tool can continue, so the
            # buttons or answer box must not be hidden behind the fold.
            expander.set_expanded(True)
        kind = self._ai_interaction_kind(message)
        signature = self._ai_gate_signature(message)
        if (parts.get("interaction") != kind
                or (kind == "gate"
                    and parts.get("gate_signature") != signature)):
            # The card changed from approval to a tab/browser gate (or the
            # other way around), so its buttons must change with it.
            self._ai_build_tool_interaction(message, parts)
        actions = parts.get("actions")
        if actions is not None:
            actions.set_visible(status == "awaiting_approval")
        answer_box = parts.get("answer_box")
        if answer_box is not None:
            answer_box.set_visible(status == "awaiting_answer")
        parts["summary"].set_label(redact_text(self._ai_tool_summary(message)))
        detail = parts.get("detail")
        detail_box = parts.get("detail_box")
        if detail is not None:
            detail_text = redact_text(self._ai_tool_detail(message))
            detail.set_label(detail_text)
            if detail_box is not None:
                detail_box.set_visible(bool(detail_text))
        warning = parts.get("warning")
        if warning is not None:
            warning_text = redact_text(str(message.get("warning") or ""))
            warning.set_label(warning_text)
            warning.set_visible(bool(warning_text.strip()))
        batch_parts = parts.get("batch_parts")
        if batch_parts is not None:
            self._ai_update_tool_batch_status(batch_parts)
        schedule = getattr(self, "_ai_schedule_context_meter", None)
        if callable(schedule):
            schedule()

    def _ai_make_tool_message(self, call_id, name, arguments, status,
                              content="", prepared=None, extra_content=None,
                              batch=None):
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
        if batch:
            message["batch"] = str(batch)
        if isinstance(extra_content, dict) and extra_content:
            message["extra_content"] = extra_content
        if isinstance(prepared, dict):
            kind = str(prepared.get("kind") or "").strip()
            if kind:
                message["kind"] = kind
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
