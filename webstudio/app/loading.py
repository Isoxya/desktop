# -*- coding: utf-8 -*-
"""Run one blocking read on a worker thread while the UI keeps painting.

Opening a project may read a large archive.  The GTK layer calls this with a
pump that iterates the main context, so the spinner still animates.  The
module itself has no GTK import and is therefore testable headlessly.
"""

import threading


class BackgroundRead:
    """Read ``worker()`` on another thread and deliver it on the caller."""

    def __init__(self, worker, on_done, on_error=None, pump=None):
        self.worker = worker
        self.on_done = on_done
        self.on_error = on_error
        self.pump = pump or self._join

    @staticmethod
    def _join(thread):
        thread.join()

    def run(self):
        result = {}

        def target():
            try:
                result["value"] = self.worker()
            except BaseException as exc:  # delivered on the calling thread
                result["error"] = exc

        thread = threading.Thread(
            target=target, daemon=True, name="webstudio-read")
        thread.start()
        self.pump(thread)

        error = result.get("error")
        if error is not None:
            if self.on_error is not None:
                self.on_error(error)
            return None
        value = result.get("value")
        if self.on_done is not None:
            return self.on_done(value)
        return value
