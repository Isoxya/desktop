#!/usr/bin/env python3
"""Smoke-test the WebView2 GTK host and its Win32 HWND under Wine.

Run this with the MSYS2 UCRT64 Python under Wine:

    tools/windows/wine-flatpak.sh 'C:\\msys64\\ucrt64\\bin\\python.exe' \
        'Z:\\var\\home\\you\\Projects\\webstudio\\tools\\windows\\webview2-host-smoke.py'

The fake controller keeps the smoke test independent of the WebView2 runtime.
It prints ``WEBVIEW2_HOST_OK`` after the host is realized, resized, navigated
and torn down.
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

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from webstudio.browser.webview2.host import WebView2Host


class FakeController:
    def __init__(self):
        self.bounds = None
        self.navigated = []
        self.closed = False
        self.focused = False

    def set_bounds(self, x, y, width, height, scale):
        self.bounds = (x, y, width, height, scale)

    def navigate(self, uri):
        self.navigated.append(uri)

    def focus(self):
        self.focused = True

    def close(self):
        self.closed = True


def main():
    app = Adw.Application(
        application_id="com.github.allaeddineomc.WebStudio.WebView2HostSmoke")
    state = {"controller": None, "factory": None, "window": None}

    def controller_factory(hwnd, bounds, scale, profile_name, host):
        state["factory"] = (hwnd, bounds, scale, profile_name)
        controller = FakeController()
        state["controller"] = controller
        return controller

    def on_activate(application):
        window = Adw.ApplicationWindow(
            application=application, title="WebView2 host smoke")
        window.set_default_size(480, 320)
        host = WebView2Host(
            controller_factory=controller_factory, profile_name="Work")
        window.set_content(host)
        state["host"] = host
        state["window"] = window
        window.present()

        def report():
            factory = state["factory"]
            controller = state["controller"]
            if factory is None or controller is None:
                print("WEBVIEW2_HOST_FAIL: controller factory not called",
                      flush=True)
                application.quit()
                return GLib.SOURCE_REMOVE

            hwnd, initial_bounds, scale, profile = factory
            if not hwnd:
                print("WEBVIEW2_HOST_FAIL: no HWND", flush=True)
                application.quit()
                return GLib.SOURCE_REMOVE
            if controller.bounds is None or controller.bounds[2] <= 0:
                print(f"WEBVIEW2_HOST_FAIL: zero bounds {controller.bounds}",
                      flush=True)
                application.quit()
                return GLib.SOURCE_REMOVE

            host.load_uri("https://example.test/")
            if controller.navigated != ["https://example.test/"]:
                print("WEBVIEW2_HOST_FAIL: navigation was not forwarded",
                      flush=True)
                application.quit()
                return GLib.SOURCE_REMOVE

            window.close()
            if not controller.closed:
                print("WEBVIEW2_HOST_FAIL: controller was not closed",
                      flush=True)
                application.quit()
                return GLib.SOURCE_REMOVE

            print(
                "WEBVIEW2_HOST_OK "
                f"hwnd=0x{hwnd:x} initial={initial_bounds} "
                f"bounds={controller.bounds} scale={scale} profile={profile}",
                flush=True)
            application.quit()
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(1000, report)

    app.connect("activate", on_activate)
    return app.run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
