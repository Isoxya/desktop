# -*- coding: utf-8 -*-
"""Result-based stall detection for read-only tools.

The loop already has an exact-call hint.  A stuck model often changes the
selector or query slightly while the page keeps returning the same text, so
the calls have different signatures.  This guard compares the result instead.
"""

import hashlib

from isoxya.ai.harness import (
    READ_ONLY_TOOL_NAMES, REPEATED_READ_ASK_AFTER, REPEATED_READ_NOTE_AFTER,
    tool_result_failed, tool_result_text,
)


class RepeatedReadResultGuard:
    """Stop a run that keeps reading the same unchanged result.

    ``RepeatedSuccessHint`` catches the same call with the same arguments.
    This guard compares the result per tool instead, ignoring the arguments.
    Each read-only tool keeps its own count, so an interleaved help or project
    call does not erase a browser read that keeps returning the same text.
    Thoughts and user questions do not reset the count: they do not change the
    page, and a stuck model often interleaves them with the same read.  A
    different result, a write, or a failure starts a new count.
    """

    def __init__(self, note_after=REPEATED_READ_NOTE_AFTER,
                 ask_after=REPEATED_READ_ASK_AFTER):
        try:
            self.note_after = max(2, int(note_after))
        except (TypeError, ValueError):
            self.note_after = REPEATED_READ_NOTE_AFTER
        try:
            self.ask_after = max(self.note_after + 1, int(ask_after))
        except (TypeError, ValueError):
            self.ask_after = self.note_after + 1
        self.reset()

    def reset(self):
        # Keep one count per read-only tool.  ``tool``, ``digest``, ``count``
        # and ``noted`` are the latest observation, kept for debugging and
        # for older callers.
        self.counts = {}
        self.tool = ""
        self.digest = ""
        self.count = 0
        self.noted = False

    def observe(self, call, result):
        """Return ``note``, ``ask`` or ``None`` for one finished call."""
        call = call if isinstance(call, dict) else {}
        name = str(call.get("name") or "").strip()
        if name == "thought":
            return None
        if name == "ask_user":
            # The user answered; the next read deserves a fresh count.
            self.reset()
            return None
        if name not in READ_ONLY_TOOL_NAMES:
            self.reset()
            return None
        if tool_result_failed(result):
            self.reset()
            return None
        text = tool_result_text(result)
        digest = hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()
        entry = self.counts.get(name)
        if entry is None or entry["digest"] != digest:
            entry = {"digest": digest, "count": 1, "noted": False}
            self.counts[name] = entry
        else:
            entry["count"] += 1
        self.tool = name
        self.digest = digest
        self.count = entry["count"]
        self.noted = entry["noted"]
        if entry["count"] >= self.ask_after:
            return "ask"
        if entry["count"] >= self.note_after and not entry["noted"]:
            entry["noted"] = True
            self.noted = True
            return "note"
        return None
