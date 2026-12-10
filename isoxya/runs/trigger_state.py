# -*- coding: utf-8 -*-
"""Persisted last-fire times for automatic project triggers.

The file lives in the application state directory, not in a project.  A
trigger's schedule is project data; when this installation last fired it is
not, and should not travel with an exported project.
"""

import json
import os
import time

from isoxya.app.paths import app_state_dir
from isoxya.utils.files import atomic_write_text

STATE_FILENAME = "triggers.json"


def _canonical(path):
    text = str(path or "").strip()
    if not text:
        return ""
    return os.path.abspath(os.path.expanduser(text))


class TriggerStateStore:
    """Read and write the small ``triggers.json`` runtime-state file."""

    def __init__(self, path=None, clock=None):
        self.path = path or os.path.join(app_state_dir(), STATE_FILENAME)
        self.clock = clock or time.time

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except FileNotFoundError:
            return {}
        except Exception as exc:
            print(f"Could not read trigger state, starting fresh: {exc}")
            return {}
        return data if isinstance(data, dict) else {}

    def last_fired(self, project_path, trigger_id):
        path = _canonical(project_path)
        project = self.load().get(path)
        if not isinstance(project, dict):
            return None
        record = project.get(str(trigger_id or ""))
        if not isinstance(record, dict):
            return None
        try:
            return float(record.get("last_fired"))
        except (TypeError, ValueError):
            return None

    def record(self, project_path, trigger_id, now=None):
        path = _canonical(project_path)
        if not path or not trigger_id:
            return False
        data = self.load()
        project = data.get(path)
        if not isinstance(project, dict):
            project = {}
            data[path] = project
        project[str(trigger_id)] = {
            "last_fired": float(self.clock() if now is None else now),
        }
        return self._write(data)

    def prune(self, project_paths):
        """Drop records for projects that are no longer visible."""
        wanted = {_canonical(path) for path in (project_paths or [])
                  if _canonical(path)}
        data = self.load()
        kept = {path: value for path, value in data.items() if path in wanted}
        if kept == data:
            return True
        return self._write(kept)

    def _write(self, data):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            atomic_write_text(
                self.path, json.dumps(data, indent=2, sort_keys=True))
            return True
        except Exception as exc:
            print(f"Could not save trigger state: {exc}")
            return False


__all__ = ["STATE_FILENAME", "TriggerStateStore"]
