# -*- coding: utf-8 -*-
"""Structured execution errors and the filters used by Catch blocks."""

import fnmatch
import re


_ERROR_CODES = (
    (TimeoutError, "timeout"),
    (ConnectionError, "connection_error"),
    (FileNotFoundError, "file_not_found"),
    (PermissionError, "permission_denied"),
    (NotADirectoryError, "not_a_directory"),
    (IsADirectoryError, "is_a_directory"),
    (KeyError, "missing_key"),
    (IndexError, "index_out_of_range"),
    (AssertionError, "assertion_failed"),
    (ValueError, "invalid_value"),
    (TypeError, "type_error"),
    (OSError, "io_error"),
    (RuntimeError, "runtime_error"),
)


class ActionError(Exception):
    """One action's failure, with enough detail to catch and report it."""

    def __init__(self, message, code="action_error", action_id="",
                 action_name="", details=None, retryable=False, cause=None):
        super().__init__(message)
        self.message = str(message)
        self.code = str(code or "action_error")
        self.action_id = str(action_id or "")
        self.action_name = str(action_name or "")
        self.details = dict(details or {})
        self.retryable = bool(retryable)
        self.cause = cause
        if cause is not None:
            self.__cause__ = cause

    def __str__(self):
        return self.message


def error_code(exc):
    """A stable code for a built-in exception."""
    if isinstance(exc, ActionError):
        return exc.code
    for error_type, code in _ERROR_CODES:
        if isinstance(exc, error_type):
            return code
    return "action_error"


def as_action_error(exc, action=None, index=None):
    """Wrap ``exc`` without losing an existing structured error."""
    if isinstance(exc, ActionError):
        return exc
    action = action or {}
    details = {
        "action": str(action.get("name") or ""),
        "action_id": str(action.get("id") or ""),
    }
    if index is not None:
        details["index"] = index
    return ActionError(
        str(exc) or type(exc).__name__,
        code=error_code(exc),
        action_id=str(action.get("id") or ""),
        action_name=str(action.get("name") or ""),
        details=details,
        retryable=False,
        cause=exc,
    )


def matches_error_filter(error, code_filter="", message_pattern=""):
    """Whether a Catch block's optional code and message filters match."""
    codes = [item.strip() for item in str(code_filter or "").split(",")
             if item.strip()]
    if codes and not any(
            fnmatch.fnmatchcase(error.code, pattern) for pattern in codes):
        return False
    pattern = str(message_pattern or "").strip()
    if pattern:
        try:
            if re.search(pattern, str(error)) is None:
                return False
        except re.error as exc:
            raise ValueError(
                f"Invalid error message pattern: {exc}") from exc
    return True
