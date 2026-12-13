# -*- coding: utf-8 -*-
"""Running prepared tool calls and recording their results."""



from isoxya.ai.agent import loop as agent_module
from isoxya.ai.agent.tools.browser import (
    browser_gate_accepted, resolve_browser_gate,
)
from isoxya.ai.agent.tools.common import ToolError
from isoxya.ai.agent.tools.registry import execute_tool, prepare_tool
from isoxya.ai.runtime.approvals import ApprovalDecision




class AIToolRunnerMixin:
    """Runs prepared tools on the GTK main thread."""

    def _ai_stop_requested(self, cancel):
        """Whether the editor's active AI run was asked to stop."""
        return bool(cancel is not None and cancel.is_set())

    def _ai_wait_for_test_run(self, message, waiter, run_id, cancel):
        """Wait on the worker for a run bar test run to finish.

        ``waiter`` is handed back by ``run_command`` after it starts the run.
        The main thread must stay free for the run bar's own event loop, so
        this method only runs from the agent worker thread.
        """
        import json

        event = getattr(waiter, "event", None)
        while event is not None and not event.wait(0.2):
            if (run_id is not None
                    and run_id != getattr(self, "_ai_run_id", None)):
                self._ai_call_main(self._ai_stop_test_run)
                raise agent_module.AgentCancelled()
            if self._ai_stop_requested(cancel):
                self._ai_call_main(self._ai_stop_test_run)
                self._ai_call_main(
                    lambda: self._ai_set_tool_status(
                        message, "cancelled", "Test run stopped."))
                raise agent_module.AgentCancelled()
        result = getattr(waiter, "result", None) or {
            "ok": False,
            "status": "failed",
            "message": "The test run ended without a result.",
        }
        status = str(result.get("status") or "")
        ok = bool(result.get("ok")) and status == "success"
        if ok:
            content = (
                f"The test run succeeded. {result.get('message') or ''}"
            ).strip()
        elif status == "stopped":
            content = (
                "The test run was stopped before it finished. "
                + str(result.get("message") or "")
            ).strip()
        else:
            content = (
                "The test run failed. "
                + str(result.get("message") or "")
            ).strip()
            failed = str(result.get("failed_action") or "").strip()
            error = str(result.get("error") or "").strip()
            if failed:
                content += f"\nFailed action: {failed}"
            if error and error not in content:
                content += f"\nError: {error}"
            content += "\nUse run_log for the full journal."
        payload = {
            "ok": ok,
            "status": status,
            "message": str(result.get("message") or ""),
            "failed_action": str(result.get("failed_action") or ""),
            "error": str(result.get("error") or ""),
            "run_id": str(result.get("run_id") or ""),
            "hint": ("Use run_log for the full journal."
                     if not ok and status != "stopped" else ""),
        }
        content += "\n" + json.dumps(payload, ensure_ascii=False)
        self._ai_call_main(
            lambda: self._ai_set_tool_status(
                message, "done" if ok else "error", content))
        self._ai_call_main(
            lambda: self._ai_start_model_wait_status(reset=True))
        return {"ok": ok, "content": content}

    def _ai_stop_test_run(self):
        """Ask the run bar to stop the run a tool started."""
        stop = getattr(self, "stop_test_run", None)
        if callable(stop):
            stop()

    def _ai_run_tool(self, call, run_id=None, cancel=None, message=None):
        """Run one tool call from the worker thread.

        Preparing and carrying out a tool both happen on the GTK main thread,
        because commands redraw the project.  A write waits on an approval
        card; the worker thread only waits on that gate, so the main loop is
        never blocked.
        """
        if cancel is None:
            cancel = getattr(self, "ai_cancel", None)
        if (run_id is not None
                and run_id != getattr(self, "_ai_run_id", None)):
            raise agent_module.AgentCancelled()
        if self._ai_stop_requested(cancel):
            raise agent_module.AgentCancelled()
        if run_id is not None:
            page_error = self._ai_page_conflict(run_id)
            if page_error:
                self._ai_cancel_active_run(page_error)
                return {
                    "ok": False,
                    "content": page_error,
                    "code": "stale_state",
                    "retryable": False,
                }

        call = call if isinstance(call, dict) else {}
        name = str(call.get("name") or "").strip()
        arguments = call.get("arguments")
        if not isinstance(arguments, dict):
            arguments = {}
        extra_content = call.get("extra_content")
        call_id = str(call.get("id") or "").strip()
        if message is None:
            message = self._ai_pending_tool_message(call_id)
        if message is None and call_id and any(
                str(entry.get("role") or "") == "tool"
                and str(entry.get("id") or "") == call_id
                for entry in (getattr(self, "ai_chat", None) or [])):
            call_id = self._ai_new_tool_call_id(run_id)
            call["id"] = call_id

        try:
            def prepare():
                nonlocal message
                if (run_id is not None
                        and run_id != getattr(self, "_ai_run_id", None)):
                    return {"prepared": None, "message": None,
                            "error": "Cancelled."}
                if self._ai_stop_requested(cancel):
                    return {"prepared": None, "message": None,
                            "error": "Cancelled."}
                request = None
                decision = None
                try:
                    prepared = prepare_tool(
                        self, name, arguments,
                        browser_anchor=getattr(
                            self, "_ai_browser_anchor", None))
                    if (self._ai_mode() == "agent"
                            and name == "run_command"
                            and not prepared.get("agent_allowed")):
                        raise ToolError(
                            "Agent mode can run actions\\execute, run\\action, "
                            "run\\document, and run\\stop, but it cannot change "
                            "the project.")
                    request, decision = self._ai_check_approval(
                        prepared, arguments, run_id)
                    if decision in (
                            ApprovalDecision.DENY,
                            ApprovalDecision.CANCEL):
                        raise ToolError(
                            self._ai_approval_denied_message(request))
                except ToolError as exc:
                    error = str(exc)
                    if message is None:
                        message = self._ai_make_tool_message(
                            call_id, name, arguments, "error", error,
                            extra_content=extra_content)
                        self._ai_add_tool_message_to_chat(message)
                    else:
                        message["name"] = name or "tool"
                        message["arguments"] = arguments
                        if (isinstance(extra_content, dict) and extra_content
                                and not message.get("extra_content")):
                            message["extra_content"] = extra_content
                        message["status"] = "error"
                        message["content"] = error
                        message.pop("gate", None)
                        self._ai_update_tool_message(message)
                        self._ai_checkpoint(force=True)
                    return {"prepared": None, "message": message,
                            "error": error}
                self._ai_remember_browser_anchor(prepared)
                is_question = prepared.get("kind") == "question"
                is_gate = prepared.get("kind") == "browser_gate"
                is_write = prepared.get("kind") in ("write", "browser_write")
                is_run = prepared.get("kind") in ("run", "do")
                if (is_write or is_run) and decision is None:
                    # A prepared approval kind must never fall through to an
                    # unapproved run just because a decision went missing.
                    decision = ApprovalDecision.ASK
                needs_approval = decision is ApprovalDecision.ASK
                if is_question or is_gate:
                    status = "awaiting_answer"
                elif needs_approval:
                    status = "awaiting_approval"
                else:
                    status = "running"
                if message is None:
                    message = self._ai_make_tool_message(
                        call_id, name, arguments, status, "", prepared,
                        extra_content=extra_content)
                    message["run_id"] = str(run_id) if run_id is not None else ""
                    self._ai_add_tool_message_to_chat(message)
                else:
                    message["name"] = name or "tool"
                    message["arguments"] = arguments
                    if (isinstance(extra_content, dict) and extra_content
                            and not message.get("extra_content")):
                        message["extra_content"] = extra_content
                    message["status"] = status
                    message["content"] = ""
                    if run_id is not None:
                        message["run_id"] = str(run_id)
                    self._ai_apply_prepared(message, prepared)
                    self._ai_update_tool_message(message)
                    self._ai_checkpoint(force=True)
                waiter = None
                if is_question or is_gate:
                    waiter = self._ai_wait_for_answer(message)
                elif needs_approval:
                    # Make the gate before the card can be clicked, so the
                    # first click always has something to open.
                    waiter = self._ai_wait_for_approval(message)
                return {"prepared": prepared, "message": message,
                        "waiter": waiter, "request": request,
                        "decision": decision}

            def reprepare():
                """Re-check the tool after a gate or an approval."""
                if (run_id is not None
                        and run_id != getattr(self, "_ai_run_id", None)):
                    return {"prepared": None, "error": "Cancelled."}
                if self._ai_stop_requested(cancel):
                    return {"prepared": None, "error": "Cancelled."}
                try:
                    fresh = prepare_tool(
                        self, name, arguments,
                        browser_anchor=getattr(
                            self, "_ai_browser_anchor", None))
                    request, decision = self._ai_check_approval(
                        fresh, arguments, run_id)
                    if decision in (
                            ApprovalDecision.DENY,
                            ApprovalDecision.CANCEL):
                        return {
                            "prepared": None,
                            "request": request,
                            "decision": decision,
                            "error": self._ai_approval_denied_message(
                                request),
                        }
                except ToolError as exc:
                    return {"prepared": None, "error": str(exc)}
                return {"prepared": fresh, "error": None,
                        "request": request, "decision": decision}

            def wait_for(waiter):
                while not waiter["event"].wait(0.1):
                    if (run_id is not None
                            and run_id != getattr(
                                self, "_ai_run_id", None)):
                        raise agent_module.AgentCancelled()
                    if self._ai_stop_requested(cancel):
                        self._ai_call_main(
                            lambda: self._ai_cancel_tool(message))
                        raise agent_module.AgentCancelled()

            def apply_fresh(fresh):
                nonlocal prepared, prepared_box
                prepared = fresh["prepared"]
                self._ai_remember_browser_anchor(prepared)
                prepared_box = {
                    "prepared": prepared,
                    "message": message,
                    "waiter": None,
                    "request": fresh.get("request"),
                    "decision": fresh.get("decision"),
                }
                self._ai_call_main(
                    lambda: self._ai_apply_prepared(message, prepared))
                self._ai_call_main(
                    lambda: self._ai_update_tool_message(message))

            prepared_box = self._ai_call_main(prepare)
            if (run_id is not None
                    and run_id != getattr(self, "_ai_run_id", None)):
                raise agent_module.AgentCancelled()
            message = prepared_box.get("message")
            prepared = prepared_box.get("prepared")
            request = prepared_box.get("request")
            decision = prepared_box.get("decision")
            if prepared is None:
                return {
                    "ok": False,
                    "content": prepared_box.get("error")
                    or "The tool could not be prepared.",
                }

            approved = False
            gate_rounds = 0
            while True:
                if prepared is None:
                    return {
                        "ok": False,
                        "content": "The tool could not be prepared.",
                    }
                kind = prepared.get("kind")
                request = prepared_box.get("request")
                decision = prepared_box.get("decision")
                if (kind in ("write", "browser_write", "run", "do")
                        and decision is None):
                    decision = ApprovalDecision.ASK
                if decision in (
                        ApprovalDecision.DENY,
                        ApprovalDecision.CANCEL):
                    error = self._ai_approval_denied_message(request)
                    self._ai_call_main(
                        lambda: self._ai_set_tool_status(
                            message, "denied", error))
                    return {"ok": False, "content": error}

                if kind == "browser_gate":
                    gate_rounds += 1
                    if gate_rounds > 3:
                        error = ("The browser kept changing while the tool "
                                 "waited, so nothing was done.")
                        message.pop("gate", None)
                        self._ai_call_main(
                            lambda: self._ai_set_tool_status(
                                message, "error", error))
                        self._ai_browser_anchor = None
                        return {"ok": False, "content": error}
                    waiter = prepared_box.get("waiter")
                    if waiter is None:
                        self._ai_call_main(
                            lambda: self._ai_set_tool_status(
                                message, "awaiting_answer"))
                        waiter = self._ai_call_main(
                            lambda: self._ai_wait_for_answer(message))
                    wait_for(waiter)
                    answer = waiter.get("answer")
                    if waiter.get("cancelled") or answer is None:
                        message.pop("gate", None)
                        self._ai_call_main(
                            lambda: self._ai_set_tool_status(
                                message, "cancelled",
                                "The user did not answer."))
                        raise agent_module.AgentCancelled()
                    if not browser_gate_accepted(
                            prepared, answer):
                        detail = str(prepared.get("detail") or "").strip()
                        content = "The user aborted this browser operation."
                        if detail:
                            content += " " + detail
                        message.pop("gate", None)
                        self._ai_call_main(
                            lambda: self._ai_set_tool_status(
                                message, "denied", content))
                        self._ai_browser_anchor = None
                        return {
                            "ok": False, "content": content,
                            "code": "denied", "retryable": False,
                        }
                    try:
                        self._ai_call_main(
                            lambda: resolve_browser_gate(
                                self, prepared))
                    except ToolError as exc:
                        error = str(exc)
                        message.pop("gate", None)
                        self._ai_call_main(
                            lambda: self._ai_set_tool_status(
                                message, "error", error))
                        self._ai_browser_anchor = None
                        return {"ok": False, "content": error}
                    fresh = self._ai_call_main(reprepare)
                    if fresh.get("prepared") is None:
                        error = (fresh.get("error")
                                 or "The browser tool could not be prepared.")
                        message.pop("gate", None)
                        self._ai_call_main(
                            lambda: self._ai_set_tool_status(
                                message, "error", error))
                        self._ai_browser_anchor = None
                        return {"ok": False, "content": error}
                    apply_fresh(fresh)
                    if prepared.get("kind") == "browser_gate":
                        # The card was built for the first gate's choices.
                        # Rather than show the wrong buttons, stop and let the
                        # user start the call again from the new state.
                        error = (str(prepared.get("question") or "")
                                 + " The browser changed again; run the tool "
                                 "again to continue.")
                        message.pop("gate", None)
                        self._ai_call_main(
                            lambda: self._ai_set_tool_status(
                                message, "error", error))
                        self._ai_browser_anchor = None
                        return {"ok": False, "content": error}
                    continue

                if kind == "question":
                    waiter = prepared_box.get("waiter")
                    if waiter is None:
                        return {
                            "ok": False,
                            "content": "The question could not be shown.",
                        }
                    wait_for(waiter)
                    answer = waiter.get("answer")
                    if waiter.get("cancelled") or answer is None:
                        self._ai_call_main(
                            lambda: self._ai_set_tool_status(
                                message, "cancelled",
                                "The user did not answer."))
                        raise agent_module.AgentCancelled()
                    return {"ok": True, "content": str(answer)}

                needs_approval = (
                    decision is ApprovalDecision.ASK and not approved)
                if needs_approval:
                    waiter = prepared_box.get("waiter")
                    if waiter is None:
                        self._ai_call_main(
                            lambda: self._ai_set_tool_status(
                                message, "awaiting_approval"))
                        waiter = self._ai_call_main(
                            lambda: self._ai_wait_for_approval(message))
                    wait_for(waiter)
                    choice = waiter.get("choice")
                    if choice == "deny":
                        self._ai_call_main(
                            lambda: self._ai_set_tool_status(
                                message, "denied", "Denied by user."))
                        return {
                            "ok": False, "content": "Denied by user.",
                            "code": "denied", "retryable": False,
                        }
                    if choice == "cancel":
                        self._ai_call_main(
                            lambda: self._ai_set_tool_status(
                                message, "cancelled", "Cancelled."))
                        raise agent_module.AgentCancelled()
                    if choice == "always" and request is not None:
                        # Scope the session rule to this command/action
                        # rather than switching on a global auto-approval.
                        self._ai_approval_service().remember(
                            request, ApprovalDecision.ALLOW_COMMAND)
                    if choice not in ("allow", "always"):
                        # A closed or lost approval card must never run the
                        # tool by accident.
                        self._ai_call_main(
                            lambda: self._ai_set_tool_status(
                                message, "denied", "Denied by user."))
                        return {
                            "ok": False, "content": "Denied by user.",
                            "code": "denied", "retryable": False,
                        }
                    approved = True
                    self._ai_call_main(
                        lambda: self._ai_set_tool_status(
                            message, "running"))
                    fresh = self._ai_call_main(reprepare)
                    if fresh.get("prepared") is None:
                        error = (fresh.get("error")
                                 or "The tool could not be rechecked.")
                        self._ai_call_main(
                            lambda: self._ai_set_tool_status(
                                message, "error", error))
                        return {"ok": False, "content": error}
                    apply_fresh(fresh)
                    continue
                break

            self._ai_call_main(
                lambda: self._ai_set_tool_status(message, "running"))
            if kind == "write":
                batch = prepared.get("commands")
                running_text = (
                    "Running the commands…"
                    if isinstance(batch, list) and len(batch) > 1
                    else "Running the command…")
            elif kind == "plan":
                running_text = "Updating the plan…"
            elif kind == "run":
                running_text = "Running the automation…"
            elif kind == "do":
                running_text = "Running the automation…"
            elif kind in ("browser_write", "browser_control"):
                running_text = "Using the built-in browser…"
            elif kind == "browser_read":
                running_text = "Reading the built-in browser…"
            else:
                running_text = "Reading the project…"
            self._ai_call_main(
                lambda: self._set_ai_status(running_text))

            if self._ai_stop_requested(cancel):
                self._ai_call_main(
                    lambda: self._ai_set_tool_status(
                        message, "cancelled", "Cancelled."))
                raise agent_module.AgentCancelled()

            def execute():
                if (run_id is not None
                        and run_id != getattr(self, "_ai_run_id", None)):
                    return {"ok": False, "content": "Cancelled."}
                try:
                    outcome = execute_tool(self, prepared)
                except Exception as exc:
                    outcome = {
                        "ok": False,
                        "content": f"Tool failed: {exc}",
                    }
                outcome = outcome if hasattr(outcome, "get") else {}
                if outcome.get("browser_anchor_set"):
                    self._ai_browser_anchor = outcome.get("browser_anchor")
                if outcome.get("await_run") is not None:
                    # The run bar owns the long-running work now.  Waiting
                    # here would block the GTK main loop, so the worker does
                    # it below, outside ``_ai_call_main``.
                    return outcome
                self._ai_sync_run_page()
                status = "done" if outcome.get("ok") else "error"
                content = str(outcome.get("content") or "")
                if not content:
                    content = "Done." if outcome.get("ok") else "The tool failed."
                self._ai_set_tool_status(message, status, content)
                self._ai_start_model_wait_status(reset=True)
                return outcome

            outcome = self._ai_call_main(execute)
            waiter = (outcome.get("await_run")
                      if hasattr(outcome, "get") else None)
            if waiter is not None:
                outcome = self._ai_wait_for_test_run(
                    message, waiter, run_id, cancel)
                self._ai_call_main(self._ai_sync_run_page)
            if (run_id is not None
                    and run_id != getattr(self, "_ai_run_id", None)):
                raise agent_module.AgentCancelled()
            return outcome
        except agent_module.AgentCancelled:
            raise
        except Exception as exc:
            error = str(exc)
            if message is not None:
                try:
                    self._ai_call_main(
                        lambda: self._ai_set_tool_status(
                            message, "error", f"Tool failed: {error}"))
                except Exception:
                    pass
            return {"ok": False, "content": f"Tool failed: {error}"}
