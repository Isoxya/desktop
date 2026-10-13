# -*- coding: utf-8 -*-
"""Names shown beside a message and the seed used for its avatar colour.

``Adw.Avatar`` derives its colour from the text it is given.  An icon-only
avatar has no stable text, so it can pick a different colour every time the
conversation is rendered.  Every message therefore gets a deterministic name
even when an icon is drawn instead of initials.
"""

import getpass
import os
from functools import lru_cache

try:  # pragma: no cover - not available on non-POSIX systems
    import pwd
except ImportError:  # pragma: no cover
    pwd = None


FALLBACK_USER_NAME = "User"
ASSISTANT_NAME = "AI"
TOOL_FALLBACK_NAME = "Tool"


@lru_cache(maxsize=1)
def os_user_name():
    """The OS account name, preferring the full name over the login name."""
    getuid = getattr(os, "getuid", None)
    if pwd is not None and getuid is not None:
        try:
            entry = pwd.getpwuid(getuid())
        except (KeyError, OSError, AttributeError):
            entry = None
        if entry is not None:
            full_name = str(getattr(entry, "pw_gecos", "") or "").split(",")[0]
            full_name = full_name.strip()
            if full_name:
                return full_name
            login = str(getattr(entry, "pw_name", "") or "").strip()
            if login:
                return login
    try:
        login = str(getpass.getuser() or "").strip()
    except Exception:
        login = ""
    return login or FALLBACK_USER_NAME


def tool_display_name(message):
    """The real tool name of a tool entry, never the literal word ``Tool``."""
    name = str((message or {}).get("name") or "").strip()
    return name or TOOL_FALLBACK_NAME


def sender_name(role, message=None):
    """The name shown above a message."""
    role = str(role or "").strip().lower()
    if role == "user":
        return os_user_name()
    if role == "tool":
        return tool_display_name(message)
    if role == "assistant":
        return ASSISTANT_NAME
    return str((message or {}).get("name") or role or ASSISTANT_NAME).strip() \
        or ASSISTANT_NAME


def avatar_text(role, message=None):
    """A stable text seed for the avatar colour.

    The seed is independent of the icon that is actually drawn, so a rerender
    cannot change the colour of the same sender.
    """
    return sender_name(role, message)
