# -*- coding: utf-8 -*-
"""Errors shared by the CDP-based embedded browser drivers."""

__all__ = [
    "CDPCancelledError", "CDPClosedError", "CDPCommandError",
    "CDPError", "CDPProtocolError", "CDPTimeoutError",
]


class CDPError(RuntimeError):
    """Base class for CDP client failures."""


class CDPClosedError(CDPError):
    """The client was closed before the operation started."""


class CDPTimeoutError(CDPError):
    """A CDP command or subscription operation timed out."""


class CDPCancelledError(CDPError):
    """A CDP command was cancelled by the caller."""


class CDPProtocolError(CDPError):
    """The browser returned malformed or unexpected CDP JSON."""


class CDPCommandError(CDPError):
    """The browser returned a CDP protocol error for a command."""

    def __init__(self, method, error):
        self.method = str(method)
        if isinstance(error, dict):
            self.error = dict(error)
            self.code = error.get("code")
            self.message = str(error.get("message") or "CDP command failed")
            self.data = error.get("data")
        else:
            self.error = {"message": str(error)}
            self.code = None
            self.message = str(error) or "CDP command failed"
            self.data = None
        suffix = f" (code {self.code})" if self.code is not None else ""
        super().__init__(f"{self.method}: {self.message}{suffix}")
