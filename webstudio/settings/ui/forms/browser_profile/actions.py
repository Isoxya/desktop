# -*- coding: utf-8 -*-
"""Browser and WebDriver settings form."""


import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")


class BrowserProfileActionsMixin:
    def on_lock_switch_toggled(self, switch, pspec):
        """Forward the lock switch to the window's confirmed lock flow.

        The confirmation is asynchronous, so the switch is not snapped back
        here: the window re-syncs it (via ``sync_lock_switch``) once the
        project's real lock state changes, including when the user cancels.
        """
        if getattr(self, "_ignore_lock_switch", False):
            return
        handler = self.on_lock_toggle
        if handler is None:
            return
        handler(None)

    def sync_lock_switch(self, locked):
        """Reflect the project's real lock state without re-triggering the flow."""
        switch = getattr(self, "lock_switch", None)
        if switch is None:
            return
        self._ignore_lock_switch = True
        try:
            switch.set_active(bool(locked))
        finally:
            self._ignore_lock_switch = False
