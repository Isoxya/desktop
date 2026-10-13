# -*- coding: utf-8 -*-
"""Process helpers with Windows implementations."""

import os
import signal
import subprocess
import sys

IS_WINDOWS = sys.platform == "win32"


def stop_process(proc, force=False):
    """Stop a child and as much of its tree as the platform allows."""
    if proc is None:
        return
    if IS_WINDOWS:
        command = ["taskkill", "/PID", str(proc.pid), "/T"]
        if force:
            command.append("/F")
        try:
            if subprocess.call(
                    command, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL) == 0:
                return
        except OSError:
            pass
        try:
            proc.kill() if force else proc.terminate()
        except OSError:
            pass
        return
    sig = signal.SIGKILL if force else signal.SIGTERM
    try:
        os.killpg(proc.pid, sig)
    except OSError:
        try:
            proc.kill() if force else proc.terminate()
        except OSError:
            pass


def _windows_process_alive(pid):
    """Check liveness with ``tasklist``.

    ``os.kill(pid, 0)`` is not a probe on Windows: Python emulates it with
    ``TerminateProcess``.  Use a read-only query instead, and fail safe (treat
    the process as alive) when ``tasklist`` itself is unavailable.
    """
    pid_text = str(pid)
    try:
        completed = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid_text}",
             "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError, TypeError, ValueError):
        return True
    if completed.returncode != 0:
        return True
    # CSV output quotes the PID, e.g. "python.exe","4242","Console",...
    return f'"{pid_text}"' in (completed.stdout or "")


def process_alive(pid):
    """Whether ``pid`` is a running process."""
    if pid == os.getpid():
        return True
    if IS_WINDOWS:
        return _windows_process_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True
    return True


def owns_process_group():
    """Whether the platform supports POSIX process groups."""
    return not IS_WINDOWS and hasattr(os, "killpg")


def popen_kwargs(start_new_session=False, pass_fds=()):
    """Platform-correct keyword arguments for ``subprocess.Popen``."""
    kwargs = {}
    if start_new_session and not IS_WINDOWS:
        kwargs["start_new_session"] = True
    elif start_new_session and IS_WINDOWS:
        try:
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        except AttributeError:
            pass
    if pass_fds and not IS_WINDOWS:
        kwargs["pass_fds"] = tuple(pass_fds)
    return kwargs


def current_uid():
    """A stable owner id, or ``None`` where there is no POSIX uid."""
    if IS_WINDOWS:
        return None
    try:
        return os.getuid()
    except AttributeError:
        return None
