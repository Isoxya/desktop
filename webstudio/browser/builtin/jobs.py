# -*- coding: utf-8 -*-
"""Worker-thread to GTK-main-loop bridge jobs."""

import threading

from gi.repository import GLib


class _Job(object):
    def __init__(self, fn, label, interruptible):
        self.fn = fn
        self.label = label
        self.interruptible = interruptible
        self.event = threading.Event()
        self.result = None
        self.error = None
        self.abandoned = False

def _run_job(job):
    if not job.abandoned:
        try:
            job.result = job.fn()
        except BaseException as exc:  # re-raised on the waiting worker thread
            job.error = exc
    job.event.set()
    return GLib.SOURCE_REMOVE
