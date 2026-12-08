# -*- coding: utf-8 -*-
"""The browser tabs a project had open when it was last saved.

Only the tab URLs and the selected tab index are kept, never page content,
history, form state or cookies.  The list is cosmetic workspace state stored
in the project file and restored when the project is opened again.  Only
ordinary web URLs (and ``about:blank``) are accepted: ``javascript:`` and
other executable schemes must never run just because a project file was
opened.  Incognito tabs are not recorded at all.
"""

DEFAULT_BROWSER_PAGE = "https://duckduckgo.com"
MAX_BROWSER_PAGE_LENGTH = 8192
MAX_BROWSER_TABS = 100
_WEB_SCHEMES = ("http://", "https://")


def normalize_browser_page(value):
    """Return a safe page URL, or ``""`` when ``value`` is not one."""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text or len(text) > MAX_BROWSER_PAGE_LENGTH:
        return ""
    if text.lower() == "about:blank":
        return "about:blank"
    if not text.lower().startswith(_WEB_SCHEMES):
        return ""
    if any(ord(character) < 32 or ord(character) == 127 for character in text):
        return ""
    return text


def empty_browser_session():
    """A session with no remembered tabs."""
    return {"tabs": [], "selected": 0}


def normalize_browser_session(value):
    """Return a valid ``{"tabs": [...], "selected": n}`` session."""
    if not isinstance(value, dict):
        return empty_browser_session()
    raw_tabs = value.get("tabs")
    if not isinstance(raw_tabs, (list, tuple)):
        return empty_browser_session()
    tabs = []
    for item in raw_tabs:
        page = normalize_browser_page(item)
        if not page:
            continue
        tabs.append(page)
        if len(tabs) >= MAX_BROWSER_TABS:
            break
    if not tabs:
        return empty_browser_session()
    try:
        selected = int(value.get("selected", 0))
    except (TypeError, ValueError):
        selected = 0
    selected = max(0, min(selected, len(tabs) - 1))
    return {"tabs": tabs, "selected": selected}


def restore_browser_session(value):
    """The tabs to open, falling back to the default page when absent."""
    session = normalize_browser_session(value)
    if not session["tabs"]:
        return {
            "tabs": [DEFAULT_BROWSER_PAGE],
            "selected": 0,
        }
    return session


__all__ = [
    "DEFAULT_BROWSER_PAGE", "MAX_BROWSER_PAGE_LENGTH", "MAX_BROWSER_TABS",
    "empty_browser_session", "normalize_browser_page",
    "normalize_browser_session", "restore_browser_session",
]
