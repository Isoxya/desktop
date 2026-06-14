# -*- coding: utf-8 -*-
"""Pump the GTK main context while a background read finishes.

This lives beside the UI because it imports GTK.  The headless
``webstudio.app.loading.BackgroundRead`` accepts it as an injected pump, so
the read orchestration stays testable without a display.
"""


def pump_main_context(thread):
    """Iterate the default GLib context until ``thread`` finishes."""
    from gi.repository import GLib

    context = GLib.MainContext.default()
    while thread.is_alive():
        while context.pending():
            context.iteration(False)
        thread.join(0.016)
