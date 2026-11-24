# -*- coding: utf-8 -*-
"""Small helpers shared by the application, the UI and the run workers."""

import threading
import time


def start_daemon_thread(target, *args, name=None, **kwargs):
    """Start a daemon thread and hand it the arguments."""
    thread = threading.Thread(
        target=target, args=args, kwargs=kwargs, daemon=True, name=name)
    thread.start()
    return thread


def log_timestamp():
    """The clock prefix used by the browser log."""
    return time.strftime("[%H:%M:%S] ")


def command_timestamp():
    """The shorter clock in a command-history row."""
    return time.strftime("%H:%M:%S")
