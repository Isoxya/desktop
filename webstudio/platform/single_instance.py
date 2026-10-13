# -*- coding: utf-8 -*-
"""Keep one WebStudio GUI in a desktop session.

GTK's :class:`Gio.Application` gets single-instance behavior through D-Bus on
Linux.  Windows has no equivalent by default, so a named mutex stands in for
it: the first process creates the mutex and later processes see
``ERROR_ALREADY_EXISTS`` and stop before building a second window.

A lock failure never prevents the application from starting.  Refusing to
launch because Windows would not create a mutex is worse than allowing two
windows; the callers only use this as a guard against the common case.
"""

import sys

from webstudio.icon_names import APP_ID

IS_WINDOWS = sys.platform == "win32"

ERROR_ALREADY_EXISTS = 183
DEFAULT_NAME = "Local\\" + APP_ID + ".instance"


class SingleInstance:
    """A process-wide lock for the GUI, implemented with a named mutex."""

    def __init__(self, name=DEFAULT_NAME):
        self.name = str(name)
        self._handle = None

    def acquire(self):
        """Take the lock, or return ``False`` when another process has it."""
        if self._handle is not None:
            return True
        if not IS_WINDOWS:
            # GApplication already does this through D-Bus on Linux.
            return True
        try:
            handle, error = _create_mutex(self.name)
        except Exception as exc:
            print(f"Could not check for another WebStudio instance: {exc}")
            return True
        if not handle:
            print("Could not check for another WebStudio instance.")
            return True
        if error == ERROR_ALREADY_EXISTS:
            try:
                _close_handle(handle)
            except Exception as exc:
                print(f"Could not close the other instance's mutex: {exc}")
            return False
        self._handle = handle
        return True

    def release(self):
        """Drop the lock if this object still holds it."""
        handle = self._handle
        self._handle = None
        if handle is None:
            return
        try:
            _close_handle(handle)
        except Exception as exc:
            print(f"Could not release the WebStudio instance lock: {exc}")


def _create_mutex(name):
    """Create or open ``name``; return ``(handle, last_error)``."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = (
        wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    handle = kernel32.CreateMutexW(None, False, str(name))
    return handle, ctypes.get_last_error()


def _close_handle(handle):
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle(handle)
