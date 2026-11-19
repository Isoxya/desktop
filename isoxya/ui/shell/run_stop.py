# -*- coding: utf-8 -*-
"""Stopping the editor's run for a close or a quit.

The run itself lives on a worker thread.  A window that is closing has to
wait until that thread has let go of its browser, so these helpers record what
to do when the run ends instead of closing underneath it.
"""

from gi.repository import GLib


class WindowRunStopMixin:
    """Whether a run is going, and stopping it before a window closes."""

    def _run_in_progress(self):
        """Whether a run is actually going.

        A run that finished but is still on screen (``run_complete``) is not
        in progress: closing the window does not interrupt anything.
        """
        return (getattr(self, "is_running", False)
                and not getattr(self, "run_complete", False))

    def stop_run_then(self, then):
        """Stop this window's run, then call ``then`` once it has ended.

        A run that is already over calls ``then`` at once.  The quit question
        uses this: the window cannot close until its run has let go of the
        browser and its files.
        """
        if not self._run_in_progress():
            then()
            return
        self._stop_then = then
        if getattr(self, "run_failed_pending", False):
            self._stop_failed_run()
            return
        self.stop_requested = True
        self._hide_debug_controls()
        with self.pause_cond:
            self.is_paused = False
            self.pause_cond.notify_all()
        self._force_stop_active_work()

    def _continue_after_stop(self):
        """Call what a Stop and Quit was waiting for, once the run is over."""
        then = getattr(self, "_stop_then", None)
        if then is None:
            return
        self._stop_then = None
        # Let the current event finish before closing the window under it.
        GLib.idle_add(then)
