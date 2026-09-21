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

# Browser exception classes use stable names, so mapping by class name keeps
# error codes consistent across releases without importing exception classes.
_BROWSER_CODES = {
    "TimeoutException": "timeout",
    "WebDriverTimeoutException": "timeout",
    "NoSuchElementException": "element_not_found",
    "StaleElementReferenceException": "stale_element",
    "ElementClickInterceptedException": "element_click_intercepted",
    "ElementNotInteractableException": "element_not_interactable",
    "InvalidSelectorException": "invalid_selector",
    "JavascriptException": "javascript_error",
    "JavaScriptException": "javascript_error",
    "LoadFailureException": "load_failed",
    "NoSuchFrameException": "no_such_frame",
    "NoSuchWindowException": "no_such_window",
    "NoAlertPresentException": "no_alert",
    "UnexpectedTagNameException": "unexpected_tag",
    "FileUploadException": "file_upload_blocked",
    "DownloadException": "download_failed",
    "UnsupportedFeatureException": "unsupported_feature",
    "WebDriverException": "webdriver_error",
}

_RETRYABLE_CODES = frozenset({
    "timeout", "connection_error", "io_error", "stale_element",
    "element_click_intercepted", "load_failed",
})


class ActionError(Exception):
    """One action's failure, with enough detail to catch and report it."""

    def __init__(self, message, code="action_error", action_id="",
                 action_name="", details=None, retryable=False, cause=None,
                 failed_path="", failed_action=None):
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
        # Recovery metadata, filled in as the error unwinds.  ``top_index``
        # and ``pre_snapshot`` stay the top-level Retry/Skip contract; the
        # nested fields describe the exact action that failed.
        self.top_index = None
        self.pre_snapshot = None
        self.failed_path = str(failed_path or "")
        self.failed_action = failed_action or {}
        self.failed_snapshot = None
        self.frames = []
        self.retry_continuation = None

    def __str__(self):
        return self.message


def error_code(exc):
    """A stable code for a browser exception."""
    if isinstance(exc, ActionError):
        return exc.code
    browser_code = _BROWSER_CODES.get(type(exc).__name__)
    if browser_code is not None:
        return browser_code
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
    code = error_code(exc)
    return ActionError(
        str(exc) or type(exc).__name__,
        code=code,
        action_id=str(action.get("id") or ""),
        action_name=str(action.get("name") or ""),
        details=details,
        retryable=code in _RETRYABLE_CODES,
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
