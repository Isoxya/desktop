#!/usr/bin/env python3
"""Open a tiny GTK4/libadwaita window and report whether it survived.

Run this with the MSYS2 UCRT64 Python under Wine, not the host Python:

    tools/windows/wine-flatpak.sh 'C:\\msys64\\ucrt64\\bin\\python.exe' \
        'Z:\\var\\home\\you\\Projects\\webstudio\\tools\\windows\\gtk-smoke.py'

It prints ``GTK_SMOKE_OK`` after the window has been presented and then quits
without a user closing it.  Keep the script free of project imports so it can
test the toolchain before the application itself is ready.
"""

import os
import sys

os.environ.setdefault(
    "PATH", r"C:\msys64\ucrt64\bin;C:\msys64\usr\bin;" + os.environ.get("PATH", ""))
os.environ.setdefault(
    "GI_TYPELIB_PATH", r"C:\msys64\ucrt64\lib\girepository-1.0")
os.environ.setdefault(
    "GSETTINGS_SCHEMA_DIR", r"C:\msys64\ucrt64\share\glib-2.0\schemas")
os.environ.setdefault(
    "XDG_DATA_DIRS", r"C:\msys64\ucrt64\share;C:\msys64\usr\share")
os.environ.setdefault("GSK_RENDERER", "cairo")

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk


def build_window(app):
    window = Adw.ApplicationWindow(application=app, title="WebStudio GTK smoke")
    window.set_default_size(480, 240)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    box.set_margin_top(24)
    box.set_margin_bottom(24)
    box.set_margin_start(24)
    box.set_margin_end(24)
    label = Gtk.Label(label="GTK4 + libadwaita under Wine")
    label.add_css_class("title-2")
    box.append(label)
    box.append(Gtk.Label(label="The window is really on screen."))
    window.set_content(box)
    return window


def main():
    app = Adw.Application(application_id="com.github.allaeddineomc.WebStudio.GtkSmoke")

    def on_activate(application):
        window = build_window(application)
        window.present()

        def finish():
            print("GTK_SMOKE_OK", flush=True)
            application.quit()
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(1200, finish)

    app.connect("activate", on_activate)
    return app.run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
