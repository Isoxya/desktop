# -*- coding: utf-8 -*-
"""WebKit network sessions for built-in browser profiles."""

import os

from webstudio.browser.profiles.archive import prepare_working_dir
from webstudio.browser.profiles.names import (
    BUILTIN_TOKEN, ProfileSessionError, sanitize_profile_name,
)
from webstudio.browser.profiles.paths import (
    _LOCK, _SESSIONS, profile_dirs,
)
from webstudio.browser.profiles.sync import mark_dirty


def network_session(name):
    """The process-wide ``WebKit.NetworkSession`` of a built-in profile.

    The session carries the profile's data and cache directories, and its
    cookie manager persists into the working copy, so cookies and site
    storage survive restarts.  Call on the GTK main thread.

    Failure is explicit: returning a half-configured session (or letting the
    caller fall back to WebKit's shared session) is how one account can leak
    into another profile, so callers get :class:`ProfileSessionError` instead.
    """
    from gi.repository import WebKit

    name = sanitize_profile_name(name)
    # Unpack the archive on first use; browsing marks the profile dirty so
    # mutations are written back after runs and on close.
    try:
        data_dir = prepare_working_dir(name, BUILTIN_TOKEN)
        _data_dir, cache_dir = profile_dirs(name)
        os.makedirs(cache_dir, exist_ok=True)
    except Exception as exc:
        raise ProfileSessionError(
            f"Could not prepare the built-in profile '{name}': {exc}") from exc
    mark_dirty(name, BUILTIN_TOKEN)
    key = (name, data_dir)
    with _LOCK:
        session = _SESSIONS.get(key)
        if session is not None:
            return session
        try:
            session = WebKit.NetworkSession.new(data_dir, cache_dir)
            if session is None:
                raise RuntimeError("WebKit did not create a network session.")
            session.get_cookie_manager().set_persistent_storage(
                os.path.join(data_dir, "cookies.sqlite"),
                WebKit.CookiePersistentStorage.SQLITE,
            )
        except Exception as exc:
            raise ProfileSessionError(
                f"Could not open the built-in profile '{name}': {exc}") from exc
        _SESSIONS[key] = session
        return session
