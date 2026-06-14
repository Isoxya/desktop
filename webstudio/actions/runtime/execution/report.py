# -*- coding: utf-8 -*-
"""Headless run reports for debugging and observability.

A report is a small JSON document written after a run finishes.  It records
per-action timings, retry attempts, structured errors, and redacted variable
snapshots.  Reports live outside the project file and are pruned to a bounded
history, so a project archive never grows because of observability data.

The interpreter updates one report directly; the window only reads it.  This
module has no GTK imports and can be used by the future headless CLI.
"""

import copy
import json
import os
import threading
import time
import uuid

from webstudio.app.paths import app_state_dir
from webstudio.secrets.redaction import (
    redact_value as _central_redact_value,
)
from webstudio.utils.files import atomic_write_text

REPORT_VERSION = 1
REPORTS_DIR = os.path.join(app_state_dir(), "reports")
MAX_REPORTS = 20
def redact_value(value, key=None):
    """Recursively replace secret values and credential-looking names."""
    return _central_redact_value(value, key)


def redact_variables(variables):
    """A report-safe copy of a variable dictionary."""
    return redact_value(variables if isinstance(variables, dict) else {})


def error_data(error):
    """The structured error fields a report keeps."""
    if error is None:
        return None
    details = getattr(error, "details", None)
    message = getattr(error, "message", None)
    if message is None:
        message = str(error)
    return _central_redact_value({
        "code": str(getattr(error, "code", "") or ""),
        "message": message,
        "details": details if isinstance(details, dict) else {},
        "retryable": bool(getattr(error, "retryable", False)),
    })


def format_duration(seconds):
    """A short, readable duration for the report dialog."""
    try:
        seconds = max(0.0, float(seconds))
    except (TypeError, ValueError):
        return "0.0s"
    if seconds < 1:
        return f"{seconds * 1000:.0f} ms"
    if seconds < 60:
        return f"{seconds:.2f}s"
    minutes, remainder = divmod(seconds, 60)
    if minutes < 60:
        return f"{int(minutes)}m {remainder:.1f}s"
    hours, minutes = divmod(int(minutes), 60)
    return f"{hours}h {minutes}m"


def report_path_for(project_path, run_id):
    """The report file for one run; the run id is unique across projects."""
    identifier = str(run_id or "").strip() or uuid.uuid4().hex
    return os.path.join(REPORTS_DIR, f"{identifier}.json")


def _report_paths():
    """Report files, newest first."""
    try:
        names = os.listdir(REPORTS_DIR)
    except FileNotFoundError:
        return []
    paths = [os.path.join(REPORTS_DIR, name) for name in names
             if name.endswith(".json")]
    paths.sort(key=lambda path: os.path.getmtime(path), reverse=True)
    return paths


def prune_reports(max_reports=None):
    """Keep only the newest ``max_reports`` report files."""
    if max_reports is None:
        max_reports = MAX_REPORTS
    try:
        max_reports = max(0, int(max_reports))
    except (TypeError, ValueError):
        max_reports = MAX_REPORTS
    for path in _report_paths()[max_reports:]:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        except OSError as exc:
            print(f"Could not remove an old run report: {exc}")
            continue
        # Failure artifacts belong to the report, so they leave with it.
        base = os.path.splitext(path)[0]
        for suffix in (".failure.png", ".failure.html"):
            try:
                os.unlink(base + suffix)
            except FileNotFoundError:
                pass
            except OSError as exc:
                print(f"Could not remove a run report artifact: {exc}")


def load_report(path):
    """Read one report file, or ``None`` if it is missing or unusable."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return None
    except Exception as exc:
        print(f"Could not read the run report: {exc}")
        return None
    return _report_from_data(path, data)


def load_latest_report(project_path=None):
    """The newest report, optionally restricted to one project."""
    wanted = (os.path.abspath(os.fspath(project_path))
              if project_path else "")
    for path in _report_paths():
        report = load_report(path)
        if report is None:
            continue
        if wanted and os.path.abspath(report.project_path) != wanted:
            continue
        return report
    return None


def _report_from_data(path, data):
    if not isinstance(data, dict):
        return None
    if data.get("version") != REPORT_VERSION:
        return None
    report = RunReport(
        data.get("project_path", ""),
        data.get("project_name", ""),
        data.get("project_hash", ""),
        data.get("run_id", ""),
        data.get("action_count", 0),
        path=path,
    )
    report.data = data
    report._reset_action_index_locked()
    return report


def _new_action_entry(index, action, attempt=1, path=None):
    action = action if isinstance(action, dict) else {}
    key = str(path if path is not None else index)
    return {
        "index": int(index) if index is not None else 0,
        "id": str(action.get("id") or ""),
        "name": str(action.get("name") or ""),
        "path": key,
        "attempt": int(attempt or 1),
        "status": "running",
        "started_at": time.time(),
        "finished_at": None,
        "duration": 0.0,
        "error": None,
        "retries": [],
    }


class RunReport:
    """One run's timing, retry and error record.

    ``durable`` controls whether the report is written to disk.  A report is
    still useful in memory for an unsaved project; it just does not join the
    bounded history.
    """

    def __init__(self, project_path, project_name, project_hash, run_id,
                 action_count, variables=None, path=None, durable=True):
        self.project_path = (
            os.path.abspath(os.fspath(project_path)) if project_path else "")
        self.project_name = str(project_name or "")
        self.project_hash = str(project_hash or "")
        self.run_id = str(run_id or "")
        self.action_count = max(0, int(action_count or 0))
        self.durable = bool(durable)
        self.path = (
            (path or report_path_for(self.project_path, self.run_id))
            if self.durable else None)
        self._lock = threading.RLock()
        # Loop iterations reuse a path, so the newest record for a path wins.
        # Keeping that lookup in a map makes report recording linear instead
        # of rescanning every recorded action.
        self._action_index = {}
        self.data = {
            "version": REPORT_VERSION,
            "run_id": self.run_id,
            "project_path": self.project_path,
            "project_name": self.project_name,
            "project_hash": self.project_hash,
            "status": "running",
            "started_at": time.time(),
            "finished_at": None,
            "duration": 0.0,
            "message": "",
            "action_count": self.action_count,
            "completed_count": 0,
            "skipped_count": 0,
            "retry_count": 0,
            "pause_count": 0,
            "actions": [],
            "variables": redact_variables(variables or {}),
            "final_variables": {},
            "failure": None,
            "artifacts": {},
        }

    # ---- reading ---------------------------------------------------------

    @property
    def status(self):
        return str(self.data.get("status") or "")

    @property
    def actions(self):
        return self.data.get("actions", [])

    def view_snapshot(self, offset=0, limit=None):
        """A copy safe for the report dialog to read on the UI thread.

        ``limit`` pages the action list so a report with thousands of entries
        does not deep-copy and build every row at once.  The metadata,
        variables and failure record are always copied.  ``action_total`` is
        the full number of recorded actions, not the length of this page.
        """
        with self._lock:
            data = {
                key: copy.deepcopy(value)
                for key, value in self.data.items() if key != "actions"
            }
            actions = self.data.get("actions", [])
            total = len(actions)
            try:
                start = max(0, int(offset or 0))
            except (TypeError, ValueError):
                start = 0
            if limit is None:
                data["actions"] = copy.deepcopy(actions)
            else:
                try:
                    count = max(0, int(limit))
                except (TypeError, ValueError):
                    count = 0
                data["actions"] = copy.deepcopy(actions[start:start + count])
            data["action_total"] = total
            return data

    def summary(self):
        """A one-line description for a toast or window subtitle."""
        status = self.status or "running"
        return (
            f"{status.title()} in {format_duration(self.data.get('duration'))} "
            f"({self.data.get('completed_count', 0)}/"
            f"{self.data.get('action_count', 0)} actions)")

    # ---- writing ---------------------------------------------------------

    def disable(self):
        """Stop writing this report to disk without discarding its memory."""
        with self._lock:
            self.durable = False
            self.path = None

    def start(self, variables=None):
        with self._lock:
            now = time.time()
            self.data.update({
                "status": "running",
                "started_at": now,
                "finished_at": None,
                "duration": 0.0,
                "message": "",
                "actions": [],
                "completed_count": 0,
                "skipped_count": 0,
                "retry_count": 0,
                "pause_count": 0,
                "variables": redact_variables(variables or {}),
                "final_variables": {},
                "failure": None,
                "artifacts": {},
            })
            self._action_index = {}
            return self._write_locked()

    def import_completed(self, completed):
        """Seed a resumed report with actions the journal already finished."""
        with self._lock:
            now = time.time()
            for entry in completed or []:
                if not isinstance(entry, dict):
                    continue
                # Durable resume stays top-level; nested rows are journal
                # display detail, not resume positions.
                if "." in str(entry.get("path") or ""):
                    continue
                index = entry.get("index")
                try:
                    index = int(index)
                except (TypeError, ValueError):
                    continue
                action = {
                    "id": entry.get("id", ""),
                    "name": entry.get("name", ""),
                }
                record = _new_action_entry(
                    index, action, attempt=entry.get("attempt", 1),
                    path=str(index))
                record.update({
                    "status": ("skipped" if entry.get("skipped")
                               else "success"),
                    "started_at": now,
                    "finished_at": now,
                    "duration": 0.0,
                    "from_journal": True,
                })
                self.data.setdefault("actions", []).append(record)
            self._reset_action_index_locked()
            self._recount_locked()

    def action_started(self, index, action, attempt=1, path=None):
        """Start an action, or start a new attempt after a failure.

        A path identifies one position in the workflow, but loops run the
        same position many times.  A finished entry therefore gets a new
        record on the next execution; only a failed entry is reused for the
        retry that follows it.
        """
        with self._lock:
            key = str(path if path is not None else index)
            entry = self._find_action_locked(key)
            if entry is not None and entry.get("status") not in (
                    "running", "failed"):
                entry = None
            if entry is None:
                entry = _new_action_entry(
                    index, action, attempt=attempt, path=key)
                self._append_action_locked(entry)
            else:
                if entry.get("status") == "failed":
                    self._add_retry_locked(entry, {
                        "attempt": int(entry.get("attempt", 1) or 1),
                        "duration": float(entry.get("duration", 0.0) or 0.0),
                        "error": entry.get("error"),
                    })
                entry.update({
                    "attempt": int(attempt or 1),
                    "status": "running",
                    "started_at": time.time(),
                    "finished_at": None,
                    "duration": 0.0,
                    "error": None,
                })
            return entry

    def record_retry(self, index, attempt, error=None, delay=0.0, path=None):
        """Remember a retry attempt that will be followed by a new start."""
        with self._lock:
            key = str(path if path is not None else index)
            entry = self._find_action_locked(key)
            if entry is None:
                return None
            self._add_retry_locked(entry, {
                "attempt": int(attempt or 1),
                "delay": float(delay or 0.0),
                "error": error_data(error),
            })
            return entry

    def action_finished(self, index, status="success", error=None,
                        attempt=None, path=None):
        """Finish an action with its final status and duration."""
        with self._lock:
            key = str(path if path is not None else index)
            entry = self._find_action_locked(key)
            if entry is None:
                entry = _new_action_entry(index, {}, attempt=attempt or 1,
                                          path=key)
                self._append_action_locked(entry)
            finished = time.time()
            started = entry.get("started_at")
            try:
                started = float(started)
            except (TypeError, ValueError):
                started = finished
            entry.update({
                "finished_at": finished,
                "duration": max(0.0, finished - started),
                "error": error_data(error),
            })
            self._change_status_locked(entry, status)
            if attempt is not None:
                entry["attempt"] = int(attempt or 1)
            return entry

    def action_failed(self, index, error, attempt=None, path=None):
        return self.action_finished(
            index, status="failed", error=error, attempt=attempt, path=path)

    def action_skipped(self, index, action, error=None, path=None):
        with self._lock:
            key = str(path if path is not None else index)
            entry = self._find_action_locked(key)
            if entry is None:
                entry = _new_action_entry(index, action, path=key)
                self._append_action_locked(entry)
            self._change_status_locked(entry, "skipped")
            entry["error"] = error_data(error) if error is not None else (
                entry.get("error"))
            return entry

    def record_pause(self, paused=True):
        with self._lock:
            if paused:
                self.data["pause_count"] = int(
                    self.data.get("pause_count", 0) or 0) + 1
            return self.data["pause_count"]

    def capture_failure(self, driver):
        """Save a screenshot and DOM snapshot beside the report, best effort.

        A missing browser, an unsupported driver, or a read-only directory
        must never hide the actual workflow error, so every failure here is
        swallowed and simply leaves the artifact out of the report.
        """
        if not self.durable or not self.path or driver is None:
            return {}
        os.makedirs(REPORTS_DIR, exist_ok=True)
        base = os.path.splitext(self.path)[0]
        artifacts = {}
        if hasattr(driver, "save_screenshot"):
            screenshot = base + ".failure.png"
            try:
                saved = driver.save_screenshot(screenshot)
                if saved is not False and os.path.exists(screenshot):
                    artifacts["screenshot"] = screenshot
            except Exception as exc:
                print(f"Could not capture the failure screenshot: {exc}")
        try:
            dom = str(getattr(driver, "page_source", "") or "")
            if dom:
                dom_path = base + ".failure.html"
                atomic_write_text(dom_path, dom)
                artifacts["dom"] = dom_path
        except Exception as exc:
            print(f"Could not capture the failure DOM: {exc}")
        with self._lock:
            self.data["artifacts"] = artifacts
            self._write_locked()
        return artifacts

    def finish(self, status="success", message="", error=None,
               variables=None):
        """Write the terminal report, then prune the bounded history."""
        with self._lock:
            finished = time.time()
            started = self.data.get("started_at")
            try:
                started = float(started)
            except (TypeError, ValueError):
                started = finished
            self.data.update({
                "status": str(status or "success"),
                "message": redact_value(str(message or "")),
                "finished_at": finished,
                "duration": max(0.0, finished - started),
                "final_variables": redact_variables(variables or {}),
            })
            failed = next(
                (entry for entry in self.data.get("actions", [])
                 if entry.get("status") == "failed"), None)
            if error is not None or failed is not None:
                self.data["failure"] = {
                    "action": copy.deepcopy(failed),
                    "error": (error_data(error) if error is not None
                              else (failed or {}).get("error")),
                }
            else:
                # A recovered Retry/Skip run must not keep displaying the
                # previous attempt's failure as if it were final.
                self.data["failure"] = None
            self._recount_locked()
            written = self._write_locked()
            self._prune_locked()
            return written

    # ---- helpers ---------------------------------------------------------

    def _find_action_locked(self, key):
        # Loop iterations append a new record for the same path; finish the
        # newest one rather than the first iteration.
        entry = self._action_index.get(str(key))
        if entry is not None:
            return entry
        # Data loaded from an older report may not have an index yet.
        for entry in reversed(self.data.get("actions", [])):
            if str(entry.get("path")) == str(key):
                self._action_index[str(key)] = entry
                return entry
        return None

    def _append_action_locked(self, entry):
        self.data.setdefault("actions", []).append(entry)
        self._action_index[str(entry.get("path"))] = entry

    def _reset_action_index_locked(self):
        self._action_index = {
            str(entry.get("path")): entry
            for entry in self.data.get("actions", [])
        }

    def _change_status_locked(self, entry, status):
        """Change a status while keeping the report counters current."""
        old = str(entry.get("status") or "")
        new = str(status or "success")
        if old == new:
            return
        completed = int(self.data.get("completed_count", 0) or 0)
        skipped = int(self.data.get("skipped_count", 0) or 0)
        if old in ("success", "skipped"):
            completed = max(0, completed - 1)
        if old == "skipped":
            skipped = max(0, skipped - 1)
        if new in ("success", "skipped"):
            completed += 1
        if new == "skipped":
            skipped += 1
        self.data["completed_count"] = completed
        self.data["skipped_count"] = skipped
        entry["status"] = new

    def _add_retry_locked(self, entry, retry):
        entry.setdefault("retries", []).append(retry)
        self.data["retry_count"] = int(
            self.data.get("retry_count", 0) or 0) + 1

    def _recount_locked(self):
        actions = self.data.get("actions", [])
        self.data["completed_count"] = sum(
            1 for entry in actions
            if entry.get("status") in ("success", "skipped"))
        self.data["skipped_count"] = sum(
            1 for entry in actions if entry.get("status") == "skipped")
        self.data["retry_count"] = sum(
            len(entry.get("retries") or []) for entry in actions)

    def _write_locked(self):
        if not self.durable or not self.path:
            return True
        try:
            # The report is a log boundary: redact again here so a value
            # added by a future caller cannot reach disk unredacted.
            text = json.dumps(
                redact_value(self.data), indent=2, sort_keys=True,
                ensure_ascii=False, default=str)
            atomic_write_text(self.path, text)
            return True
        except Exception as exc:
            print(f"Could not write the run report: {exc}")
            return False

    def _prune_locked(self):
        if self.durable:
            prune_reports()
