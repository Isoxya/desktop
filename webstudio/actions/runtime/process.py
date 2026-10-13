# -*- coding: utf-8 -*-
"""Process and blocking-call helpers that stop when the user asks."""

import subprocess
import threading
import time


def stop_process(proc, force=False):
    """Stop a shell command and the children in its process group."""
    from webstudio.platform.process import stop_process as platform_stop
    platform_stop(proc, force=force)


def _finish_process(proc):
    """Stop a process group and return whatever it wrote before exiting."""
    stop_process(proc)
    try:
        return proc.communicate(timeout=2)
    except subprocess.TimeoutExpired:
        stop_process(proc, force=True)
        return proc.communicate()


def _write_stdin(stream, text):
    """Feed standard input without blocking the Stop/timeout watchdog."""
    try:
        stream.write(text)
        stream.flush()
    except (BrokenPipeError, OSError, ValueError):
        pass
    finally:
        try:
            stream.close()
        except (BrokenPipeError, OSError, ValueError):
            pass


def communicate_interruptibly(proc, stop_check=None, timeout=None,
                              stdin_text=None, poll=0.1):
    """Wait for ``proc`` while honoring Stop and an optional time limit.

    Returns ``(stdout, stderr, stopped, timed_out)``.  On timeout the whole
    process group is terminated, not only the direct child.
    """
    try:
        timeout = max(0.0, float(timeout or 0))
    except (TypeError, ValueError):
        timeout = 0.0
    deadline = time.monotonic() + timeout if timeout else None
    writer = None
    if stdin_text is not None and proc.stdin is not None:
        # ``communicate()`` flushes and closes ``proc.stdin`` itself, which
        # races with the writer thread and can fail on an already-closed
        # stream.  Hand ownership to the writer and hide the stream from
        # ``communicate()``; the writer closes it to signal EOF.
        stream = proc.stdin
        proc.stdin = None
        writer = threading.Thread(
            target=_write_stdin, args=(stream, stdin_text), daemon=True)
        writer.start()
    try:
        while True:
            if stop_check is not None and stop_check():
                stdout, stderr = _finish_process(proc)
                return stdout, stderr, True, False

            wait = poll
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    stdout, stderr = _finish_process(proc)
                    return stdout, stderr, False, True
                wait = min(poll, remaining)

            try:
                stdout, stderr = proc.communicate(timeout=wait)
                return stdout, stderr, False, False
            except subprocess.TimeoutExpired:
                pass
    finally:
        if writer is not None:
            writer.join(timeout=2)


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
