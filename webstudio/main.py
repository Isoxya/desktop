# -*- coding: utf-8 -*-
import sys
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw
from webstudio.ui.a11y import describe_icon_controls
from webstudio.app.window import MyAppWindow

class WebStudioApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id="com.github.allaeddineomc.webstudio")
        # Dialogs are normal windows, so this covers them too: every icon-only
        # control gets its tooltip as its accessible name when it is shown.
        self.connect("window-added", self._on_window_added)

    def _on_window_added(self, _app, window):
        window.connect("map", self._on_window_mapped)

    @staticmethod
    def _on_window_mapped(window):
        describe_icon_controls(window)

    def _on_window_destroyed(self, window):
        if getattr(self, "_main_window", None) is window:
            self._main_window = None

    def do_activate(self):
        # Reuse the existing window.  Two windows would edit the same project
        # file and silently overwrite each other's work.
        win = getattr(self, "_main_window", None)
        if win is None:
            win = MyAppWindow(application=self)
            self._main_window = win
            win.connect("destroy", self._on_window_destroyed)
        win.present()

def main():
    app = WebStudioApp()
    return app.run(sys.argv)

if __name__ == "__main__":
    sys.exit(main())
