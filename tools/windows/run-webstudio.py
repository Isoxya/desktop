#!/usr/bin/env python3
"""Launch WebStudio from this checkout with the MSYS2 UCRT64 runtime.

Use the UCRT64 Python under Wine, for example:

    tools/windows/wine-flatpak.sh 'C:\\msys64\\ucrt64\\bin\\python.exe' \
        'Z:\\var\\home\\you\\Projects\\webstudio\\tools\\windows\\run-webstudio.py'

The script only prepares the Windows test environment; packaging uses Meson
and the installed runtime instead.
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

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


def configure_wine_font():
    """Use a scalable font instead of Wine's bitmap Tahoma default.

    GTK's Win32 backend asks Windows for its UI font.  A fresh Wine prefix
    answers with ``Tahoma 8``, whose bitmap strikes look blocky and clipped in
    GTK4.  Arial is present in Wine and resolves to a scalable font.  Real
    Windows uses Segoe UI and does not need this override.
    """
    from gi.repository import Gtk

    Gtk.init()
    settings = Gtk.Settings.get_default()
    if settings is None:
        return
    font = os.environ.get("WEBSTUDIO_WINE_FONT", "Arial 11")
    try:
        settings.set_property("gtk-font-name", font)
        settings.set_property("gtk-xft-antialias", 1)
        settings.set_property("gtk-xft-hinting", 1)
        settings.set_property("gtk-xft-hintstyle", "hintslight")
    except Exception as exc:
        print(f"Could not configure the Wine font: {exc}", file=sys.stderr)
    else:
        print(f"Using Wine test font: {font}", file=sys.stderr)


configure_wine_font()

from webstudio.main import main  # noqa: E402

raise SystemExit(main())
