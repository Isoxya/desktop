# -*- coding: utf-8 -*-
"""WebView2 user-data folders and environment options.

One WebView2 environment owns the user-data folder.  Named WebStudio profiles
map to WebView2 ``ProfileName`` values inside that environment; Incognito maps
to WebView2's private-mode flag rather than to a persistent profile.
"""

import os
from dataclasses import dataclass

from webstudio.browser import profiles


ENV_DATA_DIR = "WEBSTUDIO_WEBVIEW2_DATA_DIR"
ENV_BROWSER_FOLDER = "WEBVIEW2_BROWSER_EXECUTABLE_FOLDER"
ENV_BROWSER_ARGS = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"


def user_data_folder():
    """The WebView2 user-data folder, with an environment override for tests."""
    override = str(os.environ.get(ENV_DATA_DIR) or "").strip()
    if override:
        return os.path.abspath(os.path.expanduser(override))
    local = str(os.environ.get("LOCALAPPDATA") or "").strip()
    if not local:
        local = os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return os.path.join(local, "WebStudio", "WebView2")


def browser_executable_folder():
    """An explicit Evergreen runtime folder, or ``None`` for the installed one."""
    value = str(os.environ.get(ENV_BROWSER_FOLDER) or "").strip()
    if not value:
        return None
    return os.path.abspath(os.path.expanduser(value))


def additional_browser_arguments():
    """Extra Chromium switches passed to the WebView2 browser process."""
    return str(os.environ.get(ENV_BROWSER_ARGS) or "").strip()


def profile_name(value=None):
    """A filesystem-safe WebStudio profile name."""
    return profiles.sanitize_profile_name(value or profiles.DEFAULT_PROFILE)


@dataclass(frozen=True)
class EnvironmentOptions:
    """The arguments needed to create a WebView2 environment/controller."""

    user_data_folder: str
    profile_name: str
    is_in_private_mode_enabled: bool = False
    additional_browser_arguments: str = ""


def environment_options(value=None):
    """Environment options for a WebStudio profile name."""
    name = profile_name(value)
    incognito = profiles.is_incognito(name)
    arguments = []
    if incognito:
        arguments.append("--incognito")
    extra = additional_browser_arguments()
    if extra:
        arguments.append(extra)
    return EnvironmentOptions(
        user_data_folder=user_data_folder(),
        # Private mode is a property of the controller, not a second
        # persistent profile.  Keep the profile name stable so the same
        # WebStudio profile always opens the same WebView2 profile.
        profile_name=profiles.DEFAULT_PROFILE if incognito else name,
        is_in_private_mode_enabled=incognito,
        additional_browser_arguments=" ".join(arguments),
    )


def ensure_user_data_folder():
    """Create and return the user-data folder."""
    folder = user_data_folder()
    os.makedirs(folder, exist_ok=True)
    return folder


__all__ = [
    "ENV_BROWSER_ARGS", "ENV_BROWSER_FOLDER", "ENV_DATA_DIR",
    "EnvironmentOptions", "additional_browser_arguments",
    "browser_executable_folder", "ensure_user_data_folder",
    "environment_options", "profile_name", "user_data_folder",
]
