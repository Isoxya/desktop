# -*- coding: utf-8 -*-
"""Durable run journal for opt-in crash recovery.

A journal is written after every completed top-level action, so a run that
stops unexpectedly can be resumed without repeating the actions that already
finished.  Journals are opt-in application-wide through Preferences and live
outside the project file: the ``.webstudio`` archive stays a pure project
document.

The journal is deliberately headless.  The runner owns the run lifecycle, the
interpreter reports completed actions, and this module only reads and writes
one small JSON document atomically.
"""

import hashlib
import json
import os
import threading
import time

from webstudio.actions.tree import COSMETIC_KEYS
from webstudio.app.paths import app_state_dir
from webstudio.secrets import (
    decode_secret_values, encode_secret_values, redact_value,
)
from webstudio.utils.files import atomic_write_text
from webstudio.variables import (
    BlobResolver, ProjectBlobStore, app_blob_cache, decode_file_values,
    encode_file_values,
)

JOURNAL_VERSION = 1
JOURNAL_DIR = os.path.join(app_state_dir(), "journals")

# A growing journal must not fsync after every action.  The first action and
# every twentieth action force a write; otherwise writes are coalesced for a
# short interval.  Failures, retries, skips, variable updates, and finish
# always flush so recovery never misses a transition.
JOURNAL_WRITE_INTERVAL = 0.25
JOURNAL_WRITE_EVERY = 20
# The journal keeps a bounded recent timeline.  Resume only needs next_index
# and the variable snapshot, so old completed rows can be dropped without
# changing recovery semantics.
JOURNAL_MAX_COMPLETED = 1000


def trim_completed_entries(entries, limit=JOURNAL_MAX_COMPLETED):
    """Drop the oldest completed entries and return how many were removed."""
    if not isinstance(entries, list):
        return 0
    overflow = len(entries) - max(0, int(limit))
    if overflow <= 0:
        return 0
    del entries[:overflow]
    return overflow

# Only settings that change what a run does belong in the project hash.
# Retired settings and the journal opt-in must not invalidate a saved run.
_EXECUTION_CONFIG_KEYS = (
    "browser", "browser_type", "browser_app_id", "browser_exec",
    "builtin_profile", "profile", "default_selector", "wait_timeout",
    "max_loop_iterations", "run_timeout",
)
_SUBFLOW_KEYS = (
    "id", "name", "actions", "variables", "webdriver_config",
)


def journal_path_for(project_path):
    """The journal path for a project, keyed by its absolute path."""
    if not project_path:
        return None
    path = os.path.abspath(os.fspath(project_path))
    digest = hashlib.sha256(path.encode("utf-8")).hexdigest()[:24]
    return os.path.join(JOURNAL_DIR, f"{digest}.json")


def _canonical_json(value):
    # Hashing a SecretRef must use its key, not its opaque string form.
    return json.dumps(
        encode_secret_values(value), sort_keys=True,
        separators=(",", ":"), ensure_ascii=False, default=str)


def _execution_config(config):
    config = config if isinstance(config, dict) else {}
    return {key: config[key] for key in _EXECUTION_CONFIG_KEYS
            if key in config}


def _canonical_actions(actions):
    """Actions without cosmetic row state, recursively."""
    if not isinstance(actions, list):
        return actions
    result = []
    for action in actions:
        if not isinstance(action, dict):
            result.append(action)
            continue
        copy = {key: value for key, value in action.items()
                if key not in COSMETIC_KEYS}
        if isinstance(copy.get("children"), list):
            copy["children"] = _canonical_actions(copy["children"])
        result.append(copy)
    return result


def _canonical_subflow(subflow):
    if not isinstance(subflow, dict):
        return subflow
    result = {}
    for key in _SUBFLOW_KEYS:
        if key in subflow:
            value = subflow[key]
            if key == "webdriver_config":
                value = _execution_config(value)
            elif key == "actions":
                value = _canonical_actions(value)
            result[key] = value
    return result


def canonical_project_hash(actions, variables, config=None, inputs=None,
                           outputs=None, subflows=None):
    """A stable fingerprint of everything that changes what a run does.

    The hash deliberately ignores chat, AI state, the lock flag, retired
    settings and the journal setting.  A journal whose hash no longer matches the project
    must not be resumed: the action list or its inputs changed underneath it.
    """
    subflow_data = [_canonical_subflow(item) for item in (subflows or [])]
    subflow_data.sort(key=lambda item: (
        str(item.get("id") or "") if isinstance(item, dict) else "",
        str(item.get("name") or "") if isinstance(item, dict) else "",
    ))
    payload = {
        "actions": _canonical_actions(actions or []),
        "variables": variables or {},
        "config": _execution_config(config),
        "inputs": inputs or [],
        "outputs": outputs or [],
        "subflows": subflow_data,
    }
    return hashlib.sha256(
        _canonical_json(payload).encode("utf-8")).hexdigest()


def _error_data(error):
    if error is None:
        return None
    message = getattr(error, "message", None)
    if message is None:
        message = str(error)
    return redact_value({
        "code": str(getattr(error, "code", "") or ""),
        "message": message,
        "details": getattr(error, "details", None) or {},
        "retryable": bool(getattr(error, "retryable", False)),
        "path": str(getattr(error, "failed_path", "") or ""),
    })


def _path_depth(path, depth=None):
    """The dotted path and its indentation depth."""
    path = str(path or "")
    if depth is not None:
        try:
            return path, max(0, int(depth))
        except (TypeError, ValueError):
            pass
    return path, path.count(".")


def _action_data(index, action, attempt=1, skipped=False, path=None,
                 depth=None, parent=""):
    action = action if isinstance(action, dict) else {}
    path, depth = _path_depth(
        path if path is not None else str(index), depth)
    return {
        "index": int(index),
        "path": path,
        "depth": depth,
        "parent": str(parent or ""),
        "id": str(action.get("id") or ""),
        "name": str(action.get("name") or ""),
        "attempt": int(attempt or 1),
        "skipped": bool(skipped),
    }


class RunJournal:
    """One project's run record, written atomically after each action.

    A journal is always created for the run-journal view.  ``durable``
    controls whether it is also written to disk for crash recovery.
    """

    def __init__(self, project_path, project_hash, run_id, action_count,
                 path=None, durable=True):
        self.project_path = (
            os.path.abspath(os.fspath(project_path)) if project_path else "")
        # The run-journal view always needs a journal, even when durable
        # recovery is off.  ``durable`` decides whether it is written to disk.
        self.durable = bool(durable)
        self.path = (
            (path or journal_path_for(self.project_path))
            if self.durable else None)
        self._lock = threading.RLock()
        self._last_write_time = 0.0
        self.data = {
            "version": JOURNAL_VERSION,
            "run_id": str(run_id or ""),
            "project_path": self.project_path,
            "project_hash": str(project_hash or ""),
            "action_count": int(action_count or 0),
            "status": "running",
            "started_at": time.time(),
            "updated_at": time.time(),
            "next_index": 0,
            "completed": [],
            "skipped_count": 0,
        }

    # ---- reading ---------------------------------------------------------

    @property
    def run_id(self):
        return str(self.data.get("run_id") or "")

    @property
    def status(self):
        return str(self.data.get("status") or "")

    @property
    def next_index(self):
        try:
            return max(0, int(self.data.get("next_index", 0)))
        except (TypeError, ValueError):
            return 0

    @property
    def action_count(self):
        try:
            return max(0, int(self.data.get("action_count", 0)))
        except (TypeError, ValueError):
            return 0

    @property
    def failed_index(self):
        value = self.data.get("failed_index")
        if value is None:
            return None
        try:
            return max(0, int(value))
        except (TypeError, ValueError):
            return None

    @property
    def skipped_count(self):
        try:
            return max(0, int(self.data.get("skipped_count", 0)))
        except (TypeError, ValueError):
            return 0

    @property
    def variables(self):
        value = self.data.get("variables")
        return value if isinstance(value, dict) else {}

    @property
    def pre_snapshot(self):
        value = self.data.get("pre_snapshot")
        return value if isinstance(value, dict) else None

    def view_snapshot(self):
        """The small slice of journal data the run-journal view needs.

        The full variable snapshots stay out of the view: they can be large,
        and the variables sidebar already shows the live values.
        """
        with self._lock:
            completed = [
                dict(entry) for entry in self.data.get("completed", [])
                if isinstance(entry, dict)
            ]
            failed_action = self.data.get("failed_action")
            error = self.data.get("error")
            return {
                "run_id": self.run_id,
                "project_path": str(self.data.get("project_path") or ""),
                "action_count": self.action_count,
                "next_index": self.next_index,
                "status": str(self.data.get("status") or ""),
                "started_at": self.data.get("started_at"),
                "updated_at": self.data.get("updated_at"),
                "completed": completed,
                "failed_index": self.failed_index,
                "failed_path": str(self.data.get("failed_path") or ""),
                "failed_action": (
                    dict(failed_action)
                    if isinstance(failed_action, dict) else {}),
                "error": dict(error) if isinstance(error, dict) else {},
                "skipped_count": self.skipped_count,
            }

    def is_resumable(self):
        """A journal worth offering to the user.

        A terminal journal, or a journal that already passed the last action,
        has nothing left to resume.
        """
        if self.status not in ("running", "failed"):
            return False
        if not self.durable or not self.path or not os.path.exists(self.path):
            return False
        return self.next_index < self.action_count or self.failed_index is not None

    def matches(self, project_hash):
        return bool(project_hash) and (
            str(self.data.get("project_hash") or "") == str(project_hash))

    def error(self):
        """Rebuild an ActionError-shaped object for the recovery UI."""
        data = self.data.get("error")
        if not isinstance(data, dict):
            return None
        from webstudio.actions.runtime.execution.errors import ActionError

        return ActionError(
            str(data.get("message") or "The previous run failed."),
            code=str(data.get("code") or "runtime_error"),
            details=data.get("details") if isinstance(
                data.get("details"), dict) else {},
            retryable=bool(data.get("retryable", False)),
        )

    def summary(self):
        """A short, user-facing description for the resume dialog."""
        started = self.data.get("started_at")
        try:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(started))
        except (TypeError, ValueError, OSError):
            when = "an earlier session"
        total = self.action_count
        if self.status == "failed" and self.failed_index is not None:
            position = self.failed_index + 1
            state = f"failed at action {position} of {total}"
        else:
            position = min(self.next_index + 1, max(total, 1))
            state = f"was interrupted before action {position} of {total}"
        return f"This project has an unfinished run from {when} that {state}."

    # ---- writing ---------------------------------------------------------

    def start(self, variables):
        with self._lock:
            self.data.update({
                "status": "running",
                "started_at": time.time(),
                "updated_at": time.time(),
                "next_index": 0,
                "completed": [],
                "skipped_count": 0,
                "variables": variables or {},
            })
            for key in ("failed_index", "failed_action", "failed_path",
                        "error", "pre_snapshot"):
                self.data.pop(key, None)
            return self._write_locked()

    def mark_running(self):
        with self._lock:
            self.data["status"] = "running"
            self.data["updated_at"] = time.time()
            return self._write_locked()

    def record_variables(self, variables):
        """Capture variable changes made outside a normal action result.

        A skipped Try_Catch still runs its Finally block, so the journal must
        keep the variables that cleanup produced even if the app dies before
        the next action finishes.
        """
        with self._lock:
            self.data["variables"] = variables or {}
            self.data["updated_at"] = time.time()
            return self._write_locked()

    def record_action(self, index, action, variables, attempt=1,
                      next_index=None, path=None, depth=None, parent=""):
        with self._lock:
            entry = _action_data(index, action, attempt, path=path,
                                 depth=depth, parent=parent)
            completed = self.data.setdefault("completed", [])
            completed.append(entry)
            trim_completed_entries(completed)
            self.data.update({
                "status": "running",
                "next_index": (int(index) + 1 if next_index is None
                               else int(next_index)),
                "variables": variables or {},
                "updated_at": time.time(),
            })
            for key in ("failed_index", "failed_action", "failed_path",
                        "error", "pre_snapshot"):
                self.data.pop(key, None)
            force = (len(completed) <= 1
                     or len(completed) % JOURNAL_WRITE_EVERY == 0)
            return self._write_locked(force=force)

    def record_nested_action(self, index, action, path, depth=1,
                             parent="", attempt=1, skipped=False):
        """Record one action inside a block without advancing resume state."""
        with self._lock:
            entry = _action_data(
                index, action, attempt, skipped=skipped, path=path,
                depth=depth, parent=parent)
            completed = self.data.setdefault("completed", [])
            completed.append(entry)
            trim_completed_entries(completed)
            self.data["updated_at"] = time.time()
            force = (len(completed) <= 1
                     or len(completed) % JOURNAL_WRITE_EVERY == 0)
            return self._write_locked(force=force)

    def record_failure(self, index, action, error, pre_snapshot, variables,
                       attempt=1, path=None, depth=None):
        with self._lock:
            path, depth = _path_depth(
                path if path is not None else str(index), depth)
            self.data.update({
                "status": "failed",
                "next_index": int(index),
                "failed_index": int(index),
                "failed_path": path,
                "failed_action": _action_data(
                    index, action, attempt, path=path, depth=depth),
                "error": _error_data(error),
                "pre_snapshot": pre_snapshot or {},
                "variables": variables or {},
                "updated_at": time.time(),
            })
            return self._write_locked()

    def prepare_retry(self, index, pre_snapshot, variables):
        with self._lock:
            self.data.update({
                "status": "running",
                "next_index": int(index),
                "pre_snapshot": pre_snapshot or {},
                "variables": variables or pre_snapshot or {},
                "updated_at": time.time(),
            })
            for key in ("failed_index", "failed_action", "failed_path",
                        "error"):
                self.data.pop(key, None)
            return self._write_locked()

    def prepare_skip(self, index, action, pre_snapshot, variables,
                     next_index=None):
        with self._lock:
            completed = self.data.setdefault("completed", [])
            completed.append(_action_data(index, action, skipped=True))
            trim_completed_entries(completed)
            self.data.update({
                "status": "running",
                "next_index": (int(index) + 1 if next_index is None
                               else int(next_index)),
                "skipped_count": self.skipped_count + 1,
                "pre_snapshot": pre_snapshot or {},
                "variables": variables or pre_snapshot or {},
                "updated_at": time.time(),
            })
            for key in ("failed_index", "failed_action", "failed_path",
                        "error"):
                self.data.pop(key, None)
            return self._write_locked()

    def finish(self, status="success"):
        """Write a terminal status, then remove the journal.

        Writing first means a crash between the two steps cannot leave a
        terminal run looking resumable.
        """
        with self._lock:
            self.data["status"] = str(status or "success")
            self.data["updated_at"] = time.time()
            self._write_locked()
            return self._remove_locked()

    # ---- file helpers ----------------------------------------------------

    def flush(self):
        """Force the current journal state to disk."""
        with self._lock:
            return self._write_locked(force=True)

    def _write_locked(self, force=True):
        if not self.durable:
            return True
        if not self.path:
            return False
        if not force:
            now = time.monotonic()
            if now - self._last_write_time < JOURNAL_WRITE_INTERVAL:
                return True
        try:
            # A journal has to be resumable, so it stores secret
            # references instead of values.  No backend value ever reaches
            # the journal file.
            safe = encode_file_values(encode_secret_values(self.data))
            text = json.dumps(
                safe, indent=2, sort_keys=True, ensure_ascii=False,
                default=str)
            atomic_write_text(self.path, text)
            self._last_write_time = time.monotonic()
            return True
        except Exception as exc:
            print(f"Could not write the run journal: {exc}")
            return False

    def _remove_locked(self):
        if not self.durable or not self.path:
            return True
        try:
            os.unlink(self.path)
            return True
        except FileNotFoundError:
            return True
        except OSError as exc:
            print(f"Could not remove the run journal: {exc}")
            return False


def _journal_from_data(path, data):
    if not isinstance(data, dict):
        return None
    if data.get("version") != JOURNAL_VERSION:
        return None
    project_path = str(data.get("project_path") or "")
    journal = RunJournal(
        project_path,
        str(data.get("project_hash") or ""),
        str(data.get("run_id") or ""),
        data.get("action_count", 0),
        path=path,
    )
    data = decode_secret_values(data)
    sources = [app_blob_cache()]
    if project_path:
        sources.append(ProjectBlobStore(project_path))
    journal.data = decode_file_values(data, BlobResolver(*sources))
    return journal


def load_journal(project_path):
    """Read the journal for a project, or ``None`` if it is unusable."""
    path = journal_path_for(project_path)
    if not path:
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return None
    except Exception as exc:
        print(f"Could not read the run journal: {exc}")
        return None
    journal = _journal_from_data(path, data)
    if journal is None:
        return None
    if project_path and journal.project_path and (
            os.path.abspath(os.fspath(project_path)) != journal.project_path):
        return None
    return journal


def discard_journal(project_path):
    """Remove any journal for a project."""
    path = journal_path_for(project_path)
    if not path:
        return
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError as exc:
        print(f"Could not remove the run journal: {exc}")
