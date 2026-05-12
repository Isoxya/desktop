# -*- coding: utf-8 -*-
"""URL cleanup shared by tab creation and browser actions."""

from urllib.parse import urlsplit

from webstudio.browser.ai.common import BrowserToolError


def _clean_url(url, allow_blank=False):
    value = str(url or "").strip()
    if allow_blank and not value:
        return "about:blank"
    if not value:
        raise BrowserToolError("A URL is required.")
    parsed = urlsplit(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        if allow_blank and value == "about:blank":
            return value
        raise BrowserToolError(
            "Only complete http and https URLs can be opened, not \"%s\"."
            % value)
    return value

def clean_url(url, allow_blank=False):
    return _clean_url(url, allow_blank=allow_blank)
