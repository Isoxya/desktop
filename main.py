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

    def do_activate(self):
        win = MyAppWindow(application=self)
        win.present()

def main():
    app = WebStudioApp()
    return app.run(sys.argv)

if __name__ == "__main__":
    sys.exit(main())
