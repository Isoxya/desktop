# -*- coding: utf-8 -*-
"""Validating the AI transcript and an unfinished agent run of a project."""

_TOOL_STATUSES = {
    "pending", "awaiting_approval", "awaiting_answer", "running", "done",
    "error", "denied", "cancelled",
}
MAX_TOOL_CONTENT = 100000


def _validate_chat(chat, preserve_pending=False):
    """The AI conversation of a project.

    The conversation is not worth refusing a project over, so anything that
    does not look like a message is dropped instead of raising.

    ``preserve_pending`` is used when a resumable agent run was saved.  The
    tools that were queued, awaiting an answer or approval, or running are
    then kept as they are so the run can finish them; for an ordinary project
    they are closed as cancelled, exactly like older files did.
    """
    if not isinstance(chat, list):
        return []
    messages = []
    for entry in chat:
        if not isinstance(entry, dict):
            continue
        content = entry.get("content")
        if content is None:
            content = ""
        elif not isinstance(content, str):
            content = str(content)

        role = str(entry.get("role") or "user").strip().lower()
        if role == "tool":
            name = str(entry.get("name") or "tool").strip() or "tool"
            arguments = entry.get("arguments")
            if not isinstance(arguments, dict):
                arguments = {}
            status = str(entry.get("status") or "").strip().lower()
            if status not in _TOOL_STATUSES:
                status = "done" if content.strip() else "cancelled"
            if status in ("pending", "awaiting_approval", "awaiting_answer",
                          "running"):
                if not preserve_pending:
                    status = "cancelled"
                    if content.strip():
                        content += "\n\n[The previous run was interrupted.]"
            if not content.strip() and not (
                    preserve_pending
                    and status in ("pending", "awaiting_approval",
                                   "awaiting_answer", "running")):
                if status == "denied":
                    content = "Denied by user."
                elif status == "error":
                    content = "The tool failed."
                elif status == "cancelled":
                    content = "The previous run was interrupted."
                else:
                    content = "No result was returned."
            if len(content) > MAX_TOOL_CONTENT:
                content = content[:MAX_TOOL_CONTENT] + "\n\n[Result truncated.]"
            message = {
                "role": "tool",
                "name": name,
                "arguments": arguments,
                "content": content,
                "status": status,
            }
            call_id = entry.get("id")
            if isinstance(call_id, str) and call_id.strip():
                message["id"] = call_id.strip()
            for key in ("summary", "detail", "warning", "run_id",
                        "thought_signature"):
                value = entry.get(key)
                if isinstance(value, str) and value.strip():
                    message[key] = value
            gate = entry.get("gate")
            if status == "awaiting_answer" and isinstance(gate, dict):
                reason = str(gate.get("reason") or "").strip()
                choices = []
                raw_choices = gate.get("choices")
                if isinstance(raw_choices, list):
                    for item in raw_choices:
                        if item is None or isinstance(item, (dict, list)):
                            continue
                        choice = str(item).strip()
                        if choice and choice not in choices:
                            choices.append(choice[:80])
                question = str(gate.get("question") or "").strip()
                if reason and choices:
                    message["gate"] = {
                        "reason": reason[:40],
                        "choices": choices[:8],
                        "question": question[:500],
                    }
            when = entry.get("time")
            if isinstance(when, str) and when.strip():
                message["time"] = when.strip()
            messages.append(message)
            continue

        if not content.strip():
            continue
        if role not in ("user", "assistant"):
            role = "user"
        message = {"role": role, "content": content}
        for key in ("id", "run_id"):
            value = entry.get(key)
            if isinstance(value, str) and value.strip():
                message[key] = value.strip()
        if entry.get("incomplete") and preserve_pending:
            # The app stopped while this answer was still being written.  It
            # stays on screen, but the model must not treat it as an answer.
            message["incomplete"] = True
        if entry.get("interrupted"):
            # A resumed run leaves the old partial answer visible, but it is
            # never sent to the provider as a finished assistant turn.
            message["interrupted"] = True
        # The time a message was said is shown beside it, but a message
        # without one is still a message.
        when = entry.get("time")
        if isinstance(when, str) and when.strip():
            message["time"] = when.strip()
        messages.append(message)
    return messages



_AI_RUN_STATUSES = {
    "model", "tools", "approval", "question", "interrupted", "finishing",
    "done", "cancelled", "error",
}


def _validate_ai_run(run):
    """The saved state of an unfinished agent run, or ``None``.

    Only what is needed to resume is kept.  A run that is no longer active is
    returned too, so the UI can tell a crashed run from a finished one.
    """
    if not isinstance(run, dict):
        return None
    active = bool(run.get("active"))
    cancelled = bool(run.get("cancelled"))
    status = str(run.get("status") or "").strip().lower()
    if status not in _AI_RUN_STATUSES:
        status = "interrupted" if active else "done"
    if cancelled:
        active = False
        status = "cancelled"

    validated = {
        "active": active,
        "cancelled": cancelled,
        "status": status,
    }
    for key in ("run_id", "started_at", "updated_at", "last_error"):
        value = run.get(key)
        if isinstance(value, str) and value.strip():
            validated[key] = value.strip()
    try:
        validated["retries"] = max(0, int(run.get("retries") or 0))
    except (TypeError, ValueError):
        validated["retries"] = 0
    return validated
