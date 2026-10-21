# -*- coding: utf-8 -*-
"""Keep one WebStudio GUI in a desktop session.

GTK's :class:`Gio.Application` gets single-instance behavior through D-Bus on
Linux.  Windows has no equivalent by default, so a named mutex stands in for
it: the first process creates the mutex and later processes send their file
arguments through a named pipe before exiting.

A lock failure never prevents the application from starting.  Refusing to
launch because Windows would not create a mutex is worse than allowing two
windows; the callers only use this as a guard against the common case.
"""

import json
import os
import sys
import threading
import time

from webstudio.icon_names import APP_ID

IS_WINDOWS = sys.platform == "win32"

ERROR_ALREADY_EXISTS = 183
DEFAULT_NAME = "Local\\" + APP_ID + ".instance"


def _pipe_suffix():
    """Keep separate users and terminal sessions from sharing one pipe."""
    raw = os.environ.get("SESSIONNAME") or os.environ.get("USERNAME") or ""
    return "".join(
        char if char.isalnum() or char in "-_." else "-" for char in raw)


_pipe_suffix_value = _pipe_suffix()
DEFAULT_PIPE = (
    r"\\.\pipe\WebStudio-" + APP_ID
    + ("-" + _pipe_suffix_value if _pipe_suffix_value else "")
)
PIPE_CONNECT_TIMEOUT = 10.0
PIPE_CONNECT_INTERVAL = 0.05


class SingleInstance:
    """A process-wide lock for the GUI, implemented with a named mutex."""

    def __init__(self, name=DEFAULT_NAME, pipe_name=DEFAULT_PIPE):
        self.name = str(name)
        self.pipe_name = str(pipe_name)
        self._handle = None
        self._listener = None
        self._server = None
        self._on_open = None
        self._scheduler = None
        self._stop = threading.Event()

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

    def listen(self, on_open, schedule=None):
        """Receive file arguments sent by later launches.

        ``on_open`` is called with a list of paths.  ``schedule`` should run a
        callback on the application's main loop (for example
        ``GLib.idle_add``); without it the callback runs on the pipe thread.
        This is only used by the first Windows process; Linux keeps using the
        GApplication open signal.
        """
        if not IS_WINDOWS or self._handle is None:
            return False
        self._on_open = on_open
        self._scheduler = schedule
        if self._server is not None and self._server.is_alive():
            return True
        self._stop.clear()
        thread = threading.Thread(
            target=self._listen_loop, name="WebStudio-open-pipe", daemon=True)
        self._server = thread
        thread.start()
        return True

    def forward(self, paths=()):
        """Send ``paths`` to the process that owns the mutex.

        An empty list is meaningful: it asks the running instance to show its
        window.  Returns ``True`` when a listener accepted the message.
        """
        if not IS_WINDOWS:
            return False
        payload = json.dumps(
            {"paths": [str(path) for path in paths if path]}
        ).encode("utf-8")
        deadline = time.monotonic() + PIPE_CONNECT_TIMEOUT
        while True:
            try:
                connection = _pipe_client(self.pipe_name)
            except Exception:
                if time.monotonic() >= deadline:
                    return False
                time.sleep(PIPE_CONNECT_INTERVAL)
                continue
            try:
                connection.send_bytes(payload)
                return True
            except Exception as exc:
                print(f"Could not send the file to the running WebStudio: {exc}")
                return False
            finally:
                try:
                    connection.close()
                except Exception:
                    pass

    def release(self):
        """Drop the lock and stop the pipe listener if this object owns them."""
        self._stop.set()
        listener = self._listener
        self._listener = None
        if listener is not None:
            try:
                listener.close()
            except Exception as exc:
                print(f"Could not close the WebStudio open listener: {exc}")
        self._server = None
        handle = self._handle
        self._handle = None
        if handle is None:
            return
        try:
            _close_handle(handle)
        except Exception as exc:
            print(f"Could not release the WebStudio instance lock: {exc}")

    def _listen_loop(self):
        try:
            listener = _pipe_listener(self.pipe_name)
        except Exception as exc:
            print(f"Could not listen for later WebStudio launches: {exc}")
            return
        self._listener = listener
        try:
            while not self._stop.is_set():
                try:
                    connection = listener.accept()
                except Exception:
                    break
                try:
                    payload = connection.recv_bytes(65536)
                    self._dispatch(payload)
                except Exception as exc:
                    print(f"Could not read a WebStudio launch request: {exc}")
                finally:
                    try:
                        connection.close()
                    except Exception:
                        pass
        finally:
            if self._listener is listener:
                self._listener = None

    def _dispatch(self, payload):
        try:
            message = json.loads(payload.decode("utf-8"))
        except Exception as exc:
            print(f"Could not parse a WebStudio launch request: {exc}")
            return
        paths = message.get("paths") if isinstance(message, dict) else None
        if not isinstance(paths, list):
            return
        paths = [str(path) for path in paths if path]
        callback = self._on_open
        if callback is None:
            return
        if self._scheduler is not None:
            self._scheduler(callback, paths)
        else:
            _schedule(callback, paths)


def _schedule(callback, paths):
    """Run the open callback directly; callers can supply a main-loop one."""
    callback(paths)


def _pipe_listener(address):
    """Create a Windows named-pipe listener for ``address``."""
    from multiprocessing.connection import Listener
    return Listener(address, family="AF_PIPE", authkey=None)


def _pipe_client(address):
    """Connect to a Windows named-pipe listener."""
    from multiprocessing.connection import Client
    return Client(address, family="AF_PIPE", authkey=None)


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
