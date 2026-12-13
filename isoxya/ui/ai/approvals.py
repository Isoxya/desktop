# -*- coding: utf-8 -*-
"""The approval and question cards that block a tool until answered."""

import threading

from gi.repository import Gtk, Adw, GLib
from isoxya.ai.runtime.action_policy import ActionPolicy
from isoxya.ai.runtime.approvals import (
    ApprovalDecision, ApprovalPolicy, ApprovalService,
    request_for_prepared,
)
from isoxya.app.logging import get_logger
from isoxya.secrets import redact_text

LOG = get_logger("ui.ai.approvals")

_APPROVAL_KINDS = frozenset({"write", "browser_write", "run", "do"})


class AIApprovalsMixin:
    """Asks the user to approve a write or answer a question."""

    def _ai_approval_service(self):
        """The window's session approval service.

        The capability policy is refreshed from the current AI settings, so
        toggling a capability takes effect without losing remembered rules.
        """
        service = getattr(self, "_ai_approval_service_obj", None)
        if service is None:
            service = ApprovalService()
            self._ai_approval_service_obj = service
        config = getattr(self, "ai_config", None)
        config = config if isinstance(config, dict) else {}
        blocked = ActionPolicy.from_config(config).blocked
        service.policy = ApprovalPolicy(
            denied_capabilities=frozenset(
                capability.value for capability in blocked))
        return service

    def _ai_check_approval(self, prepared, arguments, run_id):
        """Return ``(request, decision)`` for a tool call that needs one."""
        if not isinstance(prepared, dict):
            return None, None
        if prepared.get("kind") not in _APPROVAL_KINDS:
            return None, None
        request = request_for_prepared(
            prepared, arguments,
            run_id=str(run_id) if run_id is not None else "")
        decision = self._ai_approval_service().decide(request)
        return request, decision

    def _ai_approval_denied_message(self, request):
        """A readable reason for a capability or rule denial."""
        if request is None:
            return "This tool call is blocked by the AI approval policy."
        service = self._ai_approval_service()
        denied = sorted(
            request.capabilities
            & set(service.policy.denied_capabilities))
        if denied:
            return (
                "This tool call is blocked by the AI capability policy: "
                + ", ".join(denied)
                + ". Enable the capability in AI Settings or change the "
                "call.")
        return "This tool call is blocked by the AI approval policy."

    def _ai_choose_approval(self, message, choice):
        """Resolve the approval card that belongs to this tool call."""
        waiters = getattr(self, "_ai_approval_waiters", {})
        waiter = waiters.pop(id(message), None)
        self._ai_close_fallback_approval()
        if waiter is None:
            return
        waiter["choice"] = choice
        if choice == "deny":
            self._ai_set_tool_status(message, "denied", "Denied by user.")
            self._ai_start_model_wait_status(reset=True)
        elif choice == "cancel":
            self._ai_set_tool_status(message, "cancelled", "Cancelled.")
        else:
            self._ai_set_tool_status(message, "running")
            self._set_ai_status("Running the tool…")
        waiter["event"].set()

    def _ai_wait_for_answer(self, message):
        """Create the gate the worker waits on for an ask_user answer."""
        waiter = {
            "event": threading.Event(),
            "answer": None,
            "cancelled": False,
        }
        self._ai_answer_waiters[id(message)] = waiter
        self._ai_update_tool_message(message)
        self._set_ai_status("Waiting for your answer…")
        self._ai_set_run_status("question")
        self._ai_checkpoint(force=True)
        if self._ai_chat_ready():
            self.show_center_view("ai")
        else:
            GLib.idle_add(self._ai_prompt_pending_question)
        return waiter

    def _ai_choose_answer(self, message, answer, cancel=False):
        """Resolve the question card that belongs to this tool call."""
        text = "" if cancel else str(answer or "").strip()
        if not cancel and not text:
            return
        waiters = getattr(self, "_ai_answer_waiters", {})
        waiter = waiters.pop(id(message), None)
        fallback_message = getattr(
            self, "_ai_fallback_question_message", None)
        if fallback_message is None or fallback_message is message:
            self._ai_close_fallback_question()
        if waiter is None:
            return
        waiter["cancelled"] = bool(cancel)
        waiter["answer"] = None if cancel else text
        if cancel:
            # Cancelling a question ends the run.  Record that before the
            # worker wakes up, so a crash in this moment cannot resume a run
            # the user deliberately stopped.
            run = getattr(self, "ai_run", None)
            if isinstance(run, dict):
                run["cancelled"] = True
                run["active"] = False
                run["status"] = "cancelled"
                run["updated_at"] = self._ai_run_stamp()
            cancel_event = getattr(self, "ai_cancel", None)
            if cancel_event is not None:
                cancel_event.set()
            self._ai_set_tool_status(
                message, "cancelled", "The user did not answer.")
            self._set_ai_status("Stopping…")
        else:
            self._ai_set_tool_status(message, "done", text)
            self._ai_set_run_status("model")
            self._ai_start_model_wait_status(reset=True)
        waiter["event"].set()

    def _ai_wait_for_approval(self, message):
        """Create the gate the worker waits on, on the main thread."""
        waiter = {"event": threading.Event(), "choice": None}
        self._ai_approval_waiters[id(message)] = waiter
        self._ai_update_tool_message(message)
        self._set_ai_status("Waiting for approval…")
        self._ai_set_run_status("approval")
        self._ai_checkpoint(force=True)
        if self._ai_chat_ready():
            self.show_center_view("ai")
        else:
            GLib.idle_add(self._ai_prompt_pending_approval)
        return waiter

    def _ai_cancel_tool(self, message):
        """Finish a tool row after the user stopped the agent."""
        if not self._ai_owns_message(message):
            return
        waiter = getattr(self, "_ai_approval_waiters", {}).pop(
            id(message), None)
        if waiter is not None:
            waiter["choice"] = "cancel"
            waiter["event"].set()
        answer_waiter = getattr(self, "_ai_answer_waiters", {}).pop(
            id(message), None)
        if answer_waiter is not None:
            answer_waiter["cancelled"] = True
            answer_waiter["event"].set()
        self._ai_close_fallback_approval()
        self._ai_close_fallback_question()
        message.pop("gate", None)
        self._ai_set_tool_status(message, "cancelled", "Cancelled.")

    def _ai_pending_approval_message(self):
        waiters = getattr(self, "_ai_approval_waiters", {}) or {}
        for entry in reversed(getattr(self, "ai_chat", None) or []):
            if str(entry.get("role") or "") != "tool":
                continue
            if str(entry.get("status") or "").lower() != "awaiting_approval":
                continue
            waiter = waiters.get(id(entry))
            if waiter is not None and waiter.get("choice") is None:
                return entry
        return None

    def _ai_pending_answer_message(self):
        waiters = getattr(self, "_ai_answer_waiters", {}) or {}
        for entry in reversed(getattr(self, "ai_chat", None) or []):
            if str(entry.get("role") or "") != "tool":
                continue
            if str(entry.get("status") or "").lower() != "awaiting_answer":
                continue
            waiter = waiters.get(id(entry))
            if waiter is not None and not waiter["event"].is_set():
                return entry
        return None

    def _ai_close_fallback_approval(self):
        dialog = getattr(self, "_ai_fallback_dialog", None)
        handler = getattr(self, "_ai_fallback_handler_id", None)
        self._ai_fallback_dialog = None
        self._ai_fallback_message = None
        self._ai_fallback_handler_id = None
        if dialog is None:
            return
        if handler is not None:
            try:
                dialog.disconnect(handler)
            except Exception:
                pass
        try:
            dialog.close()
        except Exception:
            try:
                dialog.destroy()
            except Exception:
                pass

    def _ai_close_fallback_question(self):
        dialog = getattr(self, "_ai_fallback_question_dialog", None)
        handler = getattr(self, "_ai_fallback_question_handler_id", None)
        self._ai_fallback_question_dialog = None
        self._ai_fallback_question_message = None
        self._ai_fallback_question_handler_id = None
        if dialog is None:
            return
        if handler is not None:
            try:
                dialog.disconnect(handler)
            except Exception:
                pass
        try:
            dialog.close()
        except Exception:
            try:
                dialog.destroy()
            except Exception:
                pass

    def _ai_prompt_pending_question(self, *_args):
        """Ask a pending question on the main window when chat is closed."""
        if getattr(self, "_shutting_down", False):
            return False
        if self._ai_chat_ready():
            return False
        if getattr(self, "_ai_fallback_question_dialog", None) is not None:
            return False
        message = self._ai_pending_answer_message()
        if message is None:
            return False

        question = redact_text(self._ai_tool_summary(message))
        choices = self._ai_question_choices(message)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(6)
        entry = Gtk.Entry()
        entry.set_hexpand(True)
        radios = []
        other = None
        group = None

        if choices:
            hint = Gtk.Label(label="Choose one, or type your own answer:")
            hint.set_xalign(0.0)
            hint.set_wrap(True)
            hint.set_wrap_mode(Gtk.WrapMode.WORD)
            box.append(hint)
            for choice in choices:
                radio = Gtk.CheckButton()
                label = Gtk.Label(label=choice)
                label.set_xalign(0.0)
                label.set_wrap(True)
                label.set_wrap_mode(Gtk.WrapMode.WORD)
                label.set_max_width_chars(40)
                radio.set_child(label)
                if group is None:
                    group = radio
                else:
                    radio.set_group(group)
                radios.append((radio, choice))
                box.append(radio)
            other = Gtk.CheckButton(label="Other")
            other.set_group(group)
            box.append(other)
            entry.set_placeholder_text("Type your own answer")
            box.append(entry)
        else:
            entry.set_placeholder_text("Type your answer")
            box.append(entry)

        dialog = Adw.AlertDialog(
            heading="The AI Needs an Answer",
            body=question or "The AI needs an answer before it continues.",
        )
        dialog.set_extra_child(box)
        dialog.add_response("cancel", "Stop")
        dialog.add_response("answer", "Answer")
        dialog.set_response_appearance(
            "answer", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("answer")
        dialog.set_close_response("cancel")

        def current_answer():
            text = entry.get_text().strip()
            if choices:
                if other is not None and other.get_active():
                    return text
                for radio, choice in radios:
                    if radio.get_active():
                        return choice
                return ""
            return text

        def update_answer(*_args):
            if hasattr(dialog, "set_response_enabled"):
                dialog.set_response_enabled(
                    "answer", bool(current_answer()))

        def on_entry_changed(widget):
            if other is not None and widget.get_text().strip():
                other.set_active(True)
            update_answer()

        def on_other_toggled(button):
            if button.get_active():
                entry.grab_focus()
            update_answer()

        def submit(*_args):
            answer = current_answer()
            if not answer:
                return
            self._ai_close_fallback_question()
            self._ai_choose_answer(message, answer)

        entry.connect("changed", on_entry_changed)
        entry.connect("activate", submit)
        for radio, _choice in radios:
            radio.connect("toggled", update_answer)
        if other is not None:
            other.connect("toggled", on_other_toggled)
        # Start with nothing selected.  The user has to make the choice;
        # the dialog must not hand the model a default answer.
        update_answer()

        def on_response(dlg, response):
            if dlg is not getattr(
                    self, "_ai_fallback_question_dialog", None):
                return
            answer = current_answer()
            self._ai_fallback_question_dialog = None
            self._ai_fallback_question_message = None
            self._ai_fallback_question_handler_id = None
            if response == "answer" and answer:
                self._ai_choose_answer(message, answer)
            else:
                self._ai_choose_answer(message, None, cancel=True)

        handler = dialog.connect("response", on_response)
        self._ai_fallback_question_dialog = dialog
        self._ai_fallback_question_message = message
        self._ai_fallback_question_handler_id = handler
        try:
            dialog.present(self)
        except Exception as exc:
            LOG.warning("Could not show the AI question dialog: %s", exc)
            try:
                dialog.disconnect(handler)
            except Exception:
                pass
            self._ai_fallback_question_dialog = None
            self._ai_fallback_question_message = None
            self._ai_fallback_question_handler_id = None
            self._ai_choose_answer(message, None, cancel=True)
        return False

    def _ai_prompt_pending_approval(self, *_args):
        """Ask for a write approval on the main window when chat is closed."""
        if getattr(self, "_shutting_down", False):
            return False
        if self._ai_chat_ready():
            return False
        if getattr(self, "_ai_fallback_dialog", None) is not None:
            return False
        message = self._ai_pending_approval_message()
        if message is None:
            return False

        summary = redact_text(self._ai_tool_summary(message))
        detail = redact_text(self._ai_tool_detail(message))
        warning = redact_text(str(message.get("warning") or "")).strip()
        body = summary
        if detail and detail != summary:
            body += f"\n\n{detail}"
        if warning:
            body += f"\n\n{warning}"
        dialog = Adw.AlertDialog(
            heading="Approve AI Action?",
            body=body or "The AI wants to run an action.",
        )
        dialog.add_response("deny", "Deny")
        dialog.add_response(
            "always",
            "Always allow these runs"
            if str(message.get("kind") or "") in ("run", "do")
            else "Always allow this command")
        dialog.add_response("allow", "Allow once")
        dialog.set_response_appearance(
            "allow", Adw.ResponseAppearance.SUGGESTED)
        # Keep the safe answer as the default: a stray Enter must not approve
        # a project change or a browser action.
        dialog.set_default_response("deny")
        dialog.set_close_response("deny")
        handler = dialog.connect(
            "response", self._on_ai_fallback_approval_response)
        self._ai_fallback_dialog = dialog
        self._ai_fallback_message = message
        self._ai_fallback_handler_id = handler
        try:
            dialog.present(self)
        except Exception as exc:
            LOG.warning("Could not show the AI approval dialog: %s", exc)
            self._ai_fallback_dialog = None
            self._ai_fallback_message = None
            self._ai_fallback_handler_id = None
            # Never leave the worker waiting for a gate that has no UI.
            self._ai_choose_approval(message, "cancel")
        return False

    def _on_ai_fallback_approval_response(self, dialog, response):
        if dialog is not getattr(self, "_ai_fallback_dialog", None):
            return
        message = getattr(self, "_ai_fallback_message", None)
        self._ai_fallback_dialog = None
        self._ai_fallback_message = None
        self._ai_fallback_handler_id = None
        if message is None:
            return
        choice = response if response in ("allow", "always", "deny") else "deny"
        self._ai_choose_approval(message, choice)

    def _ai_call_main(self, callback):
        """Run a function on the GTK main thread and wait for its result."""
        box = {}
        done = threading.Event()

        def invoke():
            try:
                box["value"] = callback()
            except Exception as exc:
                box["error"] = exc
            finally:
                done.set()
            return False

        GLib.idle_add(invoke)
        done.wait()
        if "error" in box:
            raise box["error"]
        return box.get("value")
