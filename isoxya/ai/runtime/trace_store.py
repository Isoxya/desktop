# -*- coding: utf-8 -*-
"""Opt-in local trace storage.

A trace is one JSONL file per run.  Storage is explicit: the caller decides
whether a run should be written.  The store applies a per-run byte cap and a
retention count, and every line is redacted by :class:`JsonlEventSink`.
"""

import os
import time

from isoxya.app.paths import app_state_dir
from isoxya.ai.events import JsonlEventSink
from isoxya.ai.runtime.hashing import hash_text, stable_hash
from isoxya.secrets import redact_value


DEFAULT_TRACE_MAX_BYTES = 5_000_000
DEFAULT_TRACE_RETAIN_RUNS = 20


def _compact_request(event):
    """Summarize a request without persisting the whole conversation."""
    messages = event.get("messages")
    messages = messages if isinstance(messages, list) else []
    tools = event.get("tools")
    tools = tools if isinstance(tools, list) else []
    roles = []
    chars = 0
    text = []
    for message in messages:
        if not isinstance(message, dict):
            continue
        roles.append(str(message.get("role") or ""))
        content = str(message.get("content") or "")
        chars += len(content)
        text.append(content)
    compact = dict(event)
    compact.pop("messages", None)
    compact.pop("tools", None)
    compact.update({
        "message_count": len(messages),
        "roles": roles,
        "content_chars": chars,
        "content_hash": hash_text("\n".join(text)),
        "tool_count": len(tools),
        "tool_names": [
            str(((spec or {}).get("function") or {}).get("name") or "")
            for spec in tools if isinstance(spec, dict)
        ],
        "tool_schema_hash": stable_hash(tools),
    })
    return compact


def _event_for_disk(event, full=False):
    frozen = dict(event)
    if full:
        return frozen
    if str(frozen.get("kind") or "") == "model_request":
        return _compact_request(frozen)
    return frozen



def default_trace_dir():
    return os.path.join(app_state_dir(), "ai-traces")


class TraceStore:
    """Save and load redacted run traces in one local directory."""

    def __init__(self, directory=None, max_bytes=DEFAULT_TRACE_MAX_BYTES,
                 retain_runs=DEFAULT_TRACE_RETAIN_RUNS):
        self.directory = str(directory or default_trace_dir())
        self.max_bytes = max(1024, int(max_bytes or 0))
        self.retain_runs = max(1, int(retain_runs or 1))

    def path_for(self, run_id, stamp=None):
        safe = "".join(
            character for character in str(run_id or "run")
            if character.isalnum() or character in ("-", "_")
        ) or "run"
        stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
        return os.path.join(self.directory, f"{stamp}-{safe}.jsonl")

    def sink_for(self, run_id, stamp=None):
        os.makedirs(self.directory, exist_ok=True)
        path = self.path_for(run_id, stamp)
        return JsonlEventSink(path, run_id=run_id, max_bytes=self.max_bytes)

    def save_trace(self, trace, run_id=None, stamp=None, full=False):
        """Write an in-memory trace to a new JSONL file and prune.

        Full request conversations are summarized unless ``full`` is set; the
        default record keeps roles, hashes, counts, and tool names.
        """
        run_id = str(run_id or getattr(trace, "run_id", "") or "run")
        sink = self.sink_for(run_id, stamp)
        for event in getattr(trace, "events", []) or []:
            event = _event_for_disk(event, full=full)
            kind = str(event.get("kind") or "event")
            data = {
                key: value for key, value in event.items()
                if key not in ("version", "kind", "time", "seq", "at",
                               "run_id")
            }
            sink.add(kind, **data)
        return sink.path

    def load(self, path):
        """Read a saved trace file, redacting again at the boundary."""
        return [redact_value(event) for event in JsonlEventSink(path).as_events()]

    def prune(self):
        """Keep only the newest ``retain_runs`` trace files."""
        try:
            names = [
                os.path.join(self.directory, name)
                for name in os.listdir(self.directory)
                if name.endswith(".jsonl")
            ]
        except OSError:
            return []
        names.sort(key=lambda path: os.path.getmtime(path), reverse=True)
        removed = []
        for path in names[self.retain_runs:]:
            try:
                os.unlink(path)
                removed.append(path)
            except OSError:
                pass
        return removed
