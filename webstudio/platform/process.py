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
        try:
            if force:
                subprocess.call(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                proc.terminate()
            return
        except OSError:
            pass
        try:
            proc.kill()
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


def process_alive(pid):
    """Whether ``pid`` is a running process."""
    if pid == os.getpid():
        return True
    if IS_WINDOWS:
        if hasattr(os, "kill"):
            try:
                os.kill(pid, 0)
                return True
            except (OSError, PermissionError):
                # Windows returns an access error for a live privileged pid.
                return True
        return False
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
