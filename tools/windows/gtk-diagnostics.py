#!/usr/bin/env python3
"""Print the GTK/Pango settings that affect text under Wine.

Run with the MSYS2 UCRT64 Python after installing the GTK4 toolchain.  The
output shows the display scale, DPI, hinting/antialiasing, and the fonts Pango
can actually see, which is what usually explains odd text in Wine.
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
from gi.repository import Adw, Gdk, Gtk


def main():
    Adw.init()
    Gtk.init()
    display = Gdk.Display.get_default()
    print(f"display: {display.get_name() if display else None!r}")
    if display is not None:
        monitors = display.get_monitors()
        for index in range(monitors.get_n_items()):
            monitor = monitors.get_item(index)
            geometry = monitor.get_geometry()
            print(
                "monitor: "
                f"scale={monitor.get_scale_factor()} "
                f"geometry={geometry.width}x{geometry.height}+"
                f"{geometry.x}+{geometry.y}")
    settings = Gtk.Settings.get_default()
    for name in (
            "gtk-font-name", "gtk-xft-dpi", "gtk-xft-antialias",
            "gtk-xft-hinting", "gtk-xft-hintstyle", "gtk-xft-rgba",
            "gtk-hint-font-metrics", "gtk-interface-scale"):
        try:
            print(f"{name}: {settings.get_property(name)!r}")
        except Exception as exc:
            print(f"{name}: unavailable ({exc})")
    label = Gtk.Label()
    context = label.get_pango_context()
    print(f"pango font: {context.get_font_description().to_string()!r}")
    families = sorted(
        family.get_name() for family in context.get_font_map().list_families())
    print(f"pango families ({len(families)}):")
    for name in families:
        print(f"  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
