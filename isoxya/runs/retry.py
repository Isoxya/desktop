# -*- coding: utf-8 -*-
"""The whole-run budget used for automatic retries or restarts.

This is deliberately independent of widgets and of the interpreter's
action-level retry.  A run creates one budget when it begins and reuses it for
every automatic recovery attempt.  The success restart budget uses the same
count and window rules.
"""

import time

from isoxya.settings.failure import failure_max_retries, failure_retry_window


def retry_budget(config=None):
    """Build a run budget from the project configuration."""
    return RetryBudget(
        failure_max_retries(config), failure_retry_window(config))


class RetryBudget:
    """Count and time limits for automatic retries or restarts.

    ``max_retries`` of 0 means no retry-count limit; a ``window_seconds`` of
    0 means no time limit.  With both at 0 the run retries until it is stopped.
    """

    def __init__(self, max_retries, window_seconds, clock=time.monotonic):
        self.max_retries = max(0, int(max_retries))
        self.window_seconds = max(0.0, float(window_seconds))
        self.clock = clock
        self.used = 0
        self.first_failure_at = None

    def allow(self, now=None):
        """Whether another automatic retry fits the remaining budget."""
        if self.max_retries and self.used >= self.max_retries:
            return False
        if self.window_seconds <= 0 or self.first_failure_at is None:
            return True
        if now is None:
            now = self.clock()
        return (now - self.first_failure_at) < self.window_seconds

    def consume(self, now=None):
        """Record a retry and start the window at the first failure."""
        if now is None:
            now = self.clock()
        if self.first_failure_at is None:
            self.first_failure_at = now
        self.used += 1
