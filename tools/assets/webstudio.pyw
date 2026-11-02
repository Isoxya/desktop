# -*- coding: utf-8 -*-
"""Windows launcher for the portable and installed WebStudio payload.

``pythonw.exe`` starts this file with the bundled UCRT64 runtime already
selected by its own location.  The launcher then points GTK, PyGObject,
fontconfig and the bundled CEF runtime at the files beside it before importing
the app.

A ``portable.flag`` file switches the user-data directories to the
``portable`` folder next to the launcher.  The installer does not ship that
flag, so an installed copy keeps using the normal Windows AppData folders.
"""

import os
import sys
import traceback


ROOT = os.path.dirname(os.path.abspath(__file__))
RUNTIME = os.path.join(ROOT, "runtime", "ucrt64")
APP = os.path.join(ROOT, "app")


def _prepend(variable, *parts):
    value = os.pathsep.join(part for part in parts if part)
    current = os.environ.get(variable, "")
    os.environ[variable] = value + (os.pathsep + current if current else "")


def _portable_dir(name):
    path = os.path.join(ROOT, "portable", name)
    os.makedirs(path, exist_ok=True)
    return path


def configure_environment():
    os.environ.setdefault("PYTHONHOME", RUNTIME)
    _prepend("PATH", os.path.join(RUNTIME, "bin"))
    _prepend("PYTHONPATH", APP)
    _prepend("GI_TYPELIB_PATH", os.path.join(RUNTIME, "lib", "girepository-1.0"))
    _prepend("XDG_DATA_DIRS", os.path.join(RUNTIME, "share"))

    os.environ["GSETTINGS_SCHEMA_DIR"] = os.path.join(
        RUNTIME, "share", "glib-2.0", "schemas")

    fonts = os.path.join(RUNTIME, "etc", "fonts")
    if os.path.isfile(os.path.join(fonts, "fonts.conf")):
        os.environ["FONTCONFIG_FILE"] = os.path.join(fonts, "fonts.conf")
        os.environ["FONTCONFIG_PATH"] = fonts

    loaders = os.path.join(
        RUNTIME, "lib", "gdk-pixbuf-2.0", "2.10.0", "loaders")
    if os.path.isdir(loaders):
        os.environ.setdefault("GDK_PIXBUF_MODULEDIR", loaders)
        cache = os.path.join(os.path.dirname(loaders), "loaders.cache")
        if os.path.isfile(cache):
            os.environ.setdefault("GDK_PIXBUF_MODULE_FILE", cache)

    cef_runtime = os.path.join(APP, "cef2gtk", "runtime")
    if os.path.isdir(cef_runtime):
        os.environ.setdefault("CEF2GTK_RUNTIME_DIR", cef_runtime)
        os.environ.setdefault("WEBSTUDIO_CEF2GTK_DIR", cef_runtime)

    if os.path.isfile(os.path.join(ROOT, "portable.flag")):
        os.environ["WEBSTUDIO_CONFIG_HOME"] = _portable_dir("config")
        os.environ["WEBSTUDIO_DATA_HOME"] = _portable_dir("data")
        os.environ["WEBSTUDIO_CACHE_HOME"] = _portable_dir("cache")
        os.environ["WEBSTUDIO_STATE_HOME"] = _portable_dir("state")
        os.environ["WEBSTUDIO_RUNTIME_DIR"] = _portable_dir("tmp")
        cef_cache = _portable_dir(os.path.join("data", "cef2gtk"))
        os.environ["CEF2GTK_CACHE"] = cef_cache
        os.environ["WEBSTUDIO_CEF2GTK_CACHE"] = cef_cache


def show_startup_error(message):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            None, message, "WebStudio could not start", 0x10)
    except Exception:
        pass


def main():
    configure_environment()
    sys.path.insert(0, APP)
    try:
        from webstudio.main import main as app_main
        return app_main()
    except SystemExit:
        raise
    except BaseException:
        details = traceback.format_exc()
        try:
            log_dir = os.environ.get("WEBSTUDIO_STATE_HOME") or ROOT
            os.makedirs(log_dir, exist_ok=True)
            with open(os.path.join(log_dir, "startup-error.txt"),
                      "w", encoding="utf-8") as handle:
                handle.write(details)
        except OSError:
            pass
        show_startup_error(details[-3000:])
        raise


if __name__ == "__main__":
    raise SystemExit(main())
