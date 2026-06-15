# -*- coding: utf-8 -*-
import sys
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw
from webstudio.ui.window import MyAppWindow

class WebStudioApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id="com.github.allaeddineomc.webstudio")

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
