# -*- coding: utf-8 -*-
"""Gio file monitors with the debounce used by automatic-run triggers."""

import fnmatch
import os

import gi

gi.require_version("Gtk", "4.0")

from gi.repository import Gio, GLib


class GioFileChangeWatcher:
    """Watch one file or directory and debounce change notifications."""

    def __init__(self, path, pattern, debounce_seconds, on_change):
        self.path = str(path)
        self.pattern = str(pattern or "")
        self.on_change = on_change
        self.debounce_ms = max(1, int(float(debounce_seconds or 0) * 1000))
        self._monitor = None
        self._source = None
        self._stopped = False
        self.start()

    def start(self):
        if self._stopped or self._monitor is not None:
            return None
        try:
            target = Gio.File.new_for_path(self.path)
            if os.path.isdir(self.path):
                self._monitor = target.monitor_directory(
                    Gio.FileMonitorFlags.NONE, None)
            else:
                self._monitor = target.monitor_file(
                    Gio.FileMonitorFlags.NONE, None)
            self._monitor.connect("changed", self._changed)
        except Exception as exc:
            self._monitor = None
            raise OSError(
                f"Could not watch '{self.path}': {exc}") from exc
        return self._monitor

    def _changed(self, _monitor, file, _other_file, _event_type):
        if self._stopped:
            return
        if self.pattern and file is not None:
            name = file.get_basename() or ""
            if name and not fnmatch.fnmatch(name, self.pattern):
                return
        if self._source is not None:
            try:
                GLib.source_remove(self._source)
            except Exception:
                pass
        self._source = GLib.timeout_add(self.debounce_ms, self._fire)

    def _fire(self):
        self._source = None
        if not self._stopped:
            self.on_change()
        return False

    def stop(self):
        self._stopped = True
        if self._source is not None:
            try:
                GLib.source_remove(self._source)
            except Exception:
                pass
            self._source = None
        monitor, self._monitor = self._monitor, None
        if monitor is not None:
            try:
                monitor.cancel()
            except Exception:
                pass


__all__ = ["GioFileChangeWatcher"]
