# -*- coding: utf-8 -*-
"""Structured execution errors."""

from webstudio.actions.runtime.execution.errors import (
    ActionError, as_action_error, error_code, matches_error_filter,
)

__all__ = [
    "ActionError", "as_action_error", "error_code", "matches_error_filter",
]
