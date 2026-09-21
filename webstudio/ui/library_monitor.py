# -*- coding: utf-8 -*-
"""Watch a library directory and refresh a list when files appear.

The project and subflow managers are long-lived windows.  A file copied into
one of their directories by another program should show up without closing and
reopening the window, so each manager watches its own directory and asks for a
throttled refresh.
"""

import gi

gi.require_version("Gtk", "4.0")

from gi.repository import Gio, GLib

DEFAULT_DELAY_MS = 250


class DirectoryWatcher:
    """Debounced ``Gio.FileMonitor`` around one directory."""

    def __init__(self, directory, on_changed, delay_ms=DEFAULT_DELAY_MS):
        self.directory = str(directory or "")
        self.on_changed = on_changed
        self.delay_ms = delay_ms
        self._monitor = None
        self._pending = None
        self.start()

    def start(self):
        if self._monitor is not None or not self.directory:
            return None
        try:
            folder = Gio.File.new_for_path(self.directory)
            self._monitor = folder.monitor_directory(
                Gio.FileMonitorFlags.NONE, None)
        except Exception:
            self._monitor = None
            return None
        self._monitor.connect("changed", self._on_changed)
        return self._monitor

    def _on_changed(self, *_args):
        if self._pending is not None:
            return
        self._pending = GLib.timeout_add(self.delay_ms, self._fire)

    def _fire(self):
        self._pending = None
        callback = self.on_changed
        if callback is not None:
            callback()
        return GLib.SOURCE_REMOVE

    def stop(self):
        if self._pending is not None:
            GLib.source_remove(self._pending)
            self._pending = None
        if self._monitor is not None:
            try:
                self._monitor.cancel()
            except Exception:
                pass
            self._monitor = None
