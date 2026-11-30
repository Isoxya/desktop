# -*- coding: utf-8 -*-
"""The automatic restart budget used after a successful run.

It has the same shape as the failure retry budget: a count and an optional
window starting at the first restart.  The editor creates it once for the
visible run and keeps it while that run restarts itself.
"""

from isoxya.runs.retry import RetryBudget
from isoxya.settings.success import (
    success_max_restarts, success_restart_window,
)


def restart_budget(config=None):
    """Build a run restart budget from the project configuration."""
    return RetryBudget(
        success_max_restarts(config), success_restart_window(config))
