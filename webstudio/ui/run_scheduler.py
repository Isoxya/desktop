# -*- coding: utf-8 -*-
"""The GTK main loop as the run registry's clock."""

from gi.repository import GLib

from webstudio.runs.registry import RunRegistry


class GLibScheduler:
    """Timers on the GTK main loop."""

    def idle(self, function):
        GLib.idle_add(function)

    def every(self, milliseconds, function):
        return GLib.timeout_add(milliseconds, function)

    def cancel(self, handle):
        try:
            GLib.source_remove(handle)
        except Exception:
            pass


def shared_registry():
    """The application's run registry, driven by the GTK main loop."""
    return RunRegistry.shared(GLibScheduler())
