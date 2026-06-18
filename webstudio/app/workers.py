# -*- coding: utf-8 -*-
"""Small helpers for the background work the window starts."""

import threading


def start_daemon_thread(target, *args, name=None):
    """Start a daemon thread and hand it the arguments positionally."""
    thread = threading.Thread(
        target=target, args=args, daemon=True, name=name)
    thread.start()
    return thread
