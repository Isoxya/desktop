# -*- coding: utf-8 -*-
"""Process and blocking-call helpers that stop when the user asks."""

import os
import signal
import threading


def stop_process(proc, force=False):
    """Stop a shell command and the children in its process group."""
    if proc is None:
        return
    sig = signal.SIGKILL if force else signal.SIGTERM
    try:
        os.killpg(proc.pid, sig)
    except OSError:
        try:
            proc.kill() if force else proc.terminate()
        except OSError:
            pass

def run_interruptibly(parent_window, fn, *args, **kwargs):
    """Run a blocking call so Stop can abandon the wait immediately."""
    if getattr(parent_window, "stop_requested", False):
        raise RuntimeError("Stopped by user.")
    result = {}
    done = threading.Event()

    def work():
        try:
            result["value"] = fn(*args, **kwargs)
        except BaseException as exc:
            result["error"] = exc
        finally:
            done.set()

    threading.Thread(target=work, daemon=True).start()
    while not done.wait(0.1):
        if getattr(parent_window, "stop_requested", False):
            raise RuntimeError("Stopped by user.")
    if "error" in result:
        raise result["error"]
    return result.get("value")
