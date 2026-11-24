# -*- coding: utf-8 -*-
"""Chromium-based browser driver primitives shared with the CEF backend."""

from isoxya.browser.cdp.errors import (
    CDPCancelledError, CDPClosedError, CDPCommandError, CDPError,
    CDPProtocolError, CDPTimeoutError,
)

__all__ = [
    "CDPCancelledError", "CDPClosedError", "CDPCommandError",
    "CDPError", "CDPProtocolError", "CDPTimeoutError",
]
