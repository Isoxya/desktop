# -*- coding: utf-8 -*-
"""The read-only execution journal tool for the AI agent."""

import json
import time

from webstudio.ai.agent.tools.common import ToolError

_JOURNAL_ENTRY_LIMIT = 100
_JOURNAL_ENTRY_MAX = 1000
_JOURNAL_ENTRY_BYTES = 7000
_JOURNAL_TERMINAL_STATUSES = ("success", "failed", "stopped")


def _journal_snapshot(window):
    """The last run's compact journal, whether live or restored."""
    journal = getattr(window, "run_journal", None)
    if journal is not None:
        try:
            data = journal.view_snapshot()
        except Exception:
            data = None
        if isinstance(data, dict) and data.get("status"):
            return data
    snapshot = getattr(window, "_journal_view_snapshot", None)
    return snapshot if isinstance(snapshot, dict) else {}


def _journal_int(value, default=0, minimum=None):
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(minimum, number) if minimum is not None else number


def _journal_entry_depth(entry, path):
    try:
        return max(0, int(entry.get("depth")))
    except (TypeError, ValueError):
        return path.count(".")


def _journal_path_order(entry):
    parts = []
    for part in str(entry.get("path") or "").split("."):
        try:
            parts.append(int(part))
        except ValueError:
            parts.append(-1)
    return tuple(parts)


def _journal_time_text(value):
    try:
        stamp = float(value)
    except (TypeError, ValueError):
        return str(value or "")
    if stamp <= 0:
        return ""
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stamp))
    except (OSError, OverflowError, ValueError):
        return str(value)


def _journal_limit(value, default, maximum):
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(1, min(maximum, number))


def _execution_journal(window, arguments):
    """The timeline of the most recent finished run."""
    data = _journal_snapshot(window)
    status = str(data.get("status") or "").strip().lower()
    if not data or not status:
        raise ToolError(
            "No execution journal is available yet. Run the project first.")
    if status not in _JOURNAL_TERMINAL_STATUSES:
        if status == "running":
            raise ToolError(
                "The project is still running. Read the execution journal "
                "after the run finishes.")
        raise ToolError(
            f"The last execution journal has an unknown status: {status}.")

    try:
        offset = max(0, int(arguments.get("offset") or 0))
    except (TypeError, ValueError):
        offset = 0
    limit = _journal_limit(
        arguments.get("limit"), _JOURNAL_ENTRY_LIMIT, _JOURNAL_ENTRY_MAX)

    completed = data.get("completed")
    completed = completed if isinstance(completed, list) else []
    entries = []
    seen = set()
    for entry in completed:
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("path") or entry.get("index") or "").strip()
        if not path or path in seen:
            continue
        seen.add(path)
        try:
            index = int(entry.get("index"))
        except (TypeError, ValueError):
            index = None
        entries.append({
            "index": index,
            "path": path,
            "depth": _journal_entry_depth(entry, path),
            "parent": str(entry.get("parent") or ""),
            "name": str(entry.get("name") or ""),
            "state": "skipped" if entry.get("skipped") else "completed",
            "attempt": _journal_int(entry.get("attempt"), 1, 1),
        })

    failed_index = data.get("failed_index")
    try:
        failed_index = (int(failed_index)
                        if failed_index is not None else None)
    except (TypeError, ValueError):
        failed_index = None
    failed_action = data.get("failed_action")
    failed_action = failed_action if isinstance(failed_action, dict) else {}
    error = data.get("error")
    error = error if isinstance(error, dict) else {}
    failed_path = str(
        data.get("failed_path") or failed_action.get("path") or "").strip()
    if not failed_path and failed_index is not None:
        failed_path = str(failed_index)

    failure = None
    if failed_path or failed_index is not None:
        failure = {
            "index": failed_index,
            "path": failed_path,
            "name": str(failed_action.get("name") or ""),
            "error": {
                "code": str(error.get("code") or ""),
                "message": str(error.get("message") or ""),
                "path": str(error.get("path") or ""),
                "retryable": bool(error.get("retryable", False)),
                "details": (error.get("details")
                            if isinstance(error.get("details"), dict)
                            else {}),
            },
        }
        if failed_path:
            existing = next(
                (item for item in entries if item["path"] == failed_path),
                None)
            if existing is None:
                entries.append({
                    "index": failed_index,
                    "path": failed_path,
                    "depth": _journal_entry_depth(failed_action, failed_path),
                    "parent": str(failed_action.get("parent") or ""),
                    "name": str(failed_action.get("name") or ""),
                    "state": "failed",
                    "attempt": _journal_int(
                        failed_action.get("attempt"), 1, 1),
                    "error": str(error.get("message") or ""),
                })
            else:
                existing["state"] = "failed"
                existing["error"] = str(error.get("message") or "")
                if failed_index is not None:
                    existing["index"] = failed_index

    entries.sort(key=_journal_path_order)
    total_entries = len(entries)
    page = entries[offset:offset + limit]
    packed = []
    used = 0
    for entry in page:
        try:
            size = len(json.dumps(
                entry, ensure_ascii=False, default=str)) + 2
        except (TypeError, ValueError):
            size = 200
        if packed and used + size > _JOURNAL_ENTRY_BYTES:
            break
        packed.append(entry)
        used += size

    next_offset = offset + len(packed)
    result = {
        "run_id": str(data.get("run_id") or ""),
        "status": status,
        "started_at": _journal_time_text(data.get("started_at")),
        "updated_at": _journal_time_text(data.get("updated_at")),
        "duration_seconds": None,
        "action_count": _journal_int(data.get("action_count"), 0, 0),
        "next_index": _journal_int(data.get("next_index"), 0, 0),
        "completed_entries": sum(
            1 for entry in entries if entry["state"] == "completed"),
        "skipped_count": _journal_int(data.get("skipped_count"), 0, 0),
        "entries": packed,
        "offset": offset,
        "returned_entries": len(packed),
        "total_entries": total_entries,
        "truncated": next_offset < total_entries,
        "hint": (
            "Dotted paths such as 0.1 are nested actions. Read failure "
            "first for a failed run, then use project_overview, get_action, "
            "and get_variable to inspect the current project."
        ),
    }
    try:
        started = float(data.get("started_at"))
        updated = float(data.get("updated_at"))
        if started > 0 and updated >= started:
            result["duration_seconds"] = round(updated - started, 3)
    except (TypeError, ValueError):
        pass
    if next_offset < total_entries:
        result["next_offset"] = next_offset
    if failure is not None:
        result["failure"] = failure
    return result
