# -*- coding: utf-8 -*-
"""Per-document command history, undo state and journal view snapshots.

Switching to one of the project's subflows and back is a document switch
inside one main project: the user expects the console and the run timeline
they left behind. Opening another main project is not: those histories must
not leak into the new project.  This module keeps that decision and the saved
states headless so the window mixin only moves dictionaries around.
"""

import os
from collections import namedtuple


SwitchPlan = namedtuple(
    "SwitchPlan", "save_document restore_document discard_main")


def _normalize(path):
    return os.path.abspath(os.fspath(path)) if path else ""


def same_document(left, right):
    """Whether two paths name the same project document."""
    left = _normalize(left)
    right = _normalize(right)
    return bool(left and right and left == right)


def switch_plan(previous_document, previous_main, next_document, next_main):
    """Decide what to preserve when moving to ``next_document``.

    A missing previous main means there is nothing to flush (for example on
    the first project of the session).  A different main project flushes the
    old one instead of restoring anything.
    """
    if not previous_document:
        return SwitchPlan("", "", "")
    previous_main = _normalize(previous_main)
    next_main = _normalize(next_main)
    if previous_main and next_main and previous_main == next_main:
        return SwitchPlan(
            save_document=previous_document,
            restore_document=next_document,
            discard_main="",
        )
    if previous_main:
        return SwitchPlan("", "", previous_main)
    return SwitchPlan("", "", "")


class DocumentSessions:
    """Saved history and journal snapshots keyed by document path."""

    def __init__(self):
        self._records = {}

    def save(self, document_path, main_path, state):
        key = _normalize(document_path)
        if not key:
            return False
        self._records[key] = {
            "main": _normalize(main_path) or key,
            "state": state,
        }
        return True

    def restore(self, document_path):
        record = self._records.get(_normalize(document_path))
        return record["state"] if record is not None else None

    def discard(self, document_path):
        return self._records.pop(_normalize(document_path), None) is not None

    def paths_for_main(self, main_path):
        main_key = _normalize(main_path)
        if not main_key:
            return []
        return [path for path, record in self._records.items()
                if record.get("main") == main_key]

    def discard_main(self, main_path):
        removed = []
        for path in self.paths_for_main(main_path):
            self._records.pop(path, None)
            removed.append(path)
        return removed

    def __len__(self):
        return len(self._records)
