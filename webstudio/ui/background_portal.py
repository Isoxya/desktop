# -*- coding: utf-8 -*-
"""Telling the desktop that WebStudio may keep running without a window.

The Background portal is how a sandboxed (or any well-behaved) application
asks to stay alive in the background, and how it says what it is doing there.
The desktop then lists it with the other background apps, where the user can
see and stop it.  Every call is a request that may be refused or may not be
answered (no portal, an older version), so none of them is allowed to matter
to the application: failures are only noted.
"""


from gi.repository import Gio, GLib

PORTAL = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
INTERFACE = "org.freedesktop.portal.Background"

REASON = "Keep running after the window is closed, until you quit it."


def _call(method, parameters):
    """Send one portal request without waiting for the answer."""
    try:
        connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error as exc:
        print(f"No session bus for the background portal: {exc.message}")
        return False

    def done(source, result):
        try:
            source.call_finish(result)
        except GLib.Error as exc:
            print(f"The background portal said no ({method}): {exc.message}")

    connection.call(
        PORTAL, PATH, INTERFACE, method, parameters, None,
        Gio.DBusCallFlags.NONE, 5000, None, done)
    return True


def request_background(reason=REASON):
    """Ask to be allowed to run in the background."""
    options = {
        "reason": GLib.Variant("s", reason),
        "autostart": GLib.Variant("b", False),
        "dbus-activatable": GLib.Variant("b", False),
    }
    return _call("RequestBackground",
                 GLib.Variant("(sa{sv})", ("", options)))


def set_status(message):
    """Say what the application is doing in the background ("" for nothing)."""
    return _call("SetStatus", GLib.Variant(
        "(a{sv})", ({"message": GLib.Variant("s", str(message or ""))},)))
