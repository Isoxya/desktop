# -*- coding: utf-8 -*-
"""Small helpers for the background work the window starts."""

import threading


def start_daemon_thread(target, *args, name=None, **kwargs):
    """Start a daemon thread and hand it the arguments."""
    thread = threading.Thread(
        target=target, args=args, kwargs=kwargs, daemon=True, name=name)
    thread.start()
    return thread
