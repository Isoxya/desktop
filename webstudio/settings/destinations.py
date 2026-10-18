# -*- coding: utf-8 -*-
"""The Settings window's sidebar, in display order.

Kept headless so the order, icons, and default page can be tested without a
GTK display.  Each entry is ``(id, title, subtitle, icon_name)``.
"""

DEFAULT_DESTINATION = "preferences"

DESTINATIONS = (
    ("preferences", "Preferences",
     "Execution, variables and debugging defaults",
     "preferences-system-symbolic"),
    ("ai_settings", "AI Settings",
     "Provider, model and request options",
     "chat-message-new-symbolic"),
    ("profile_manager", "Profile Manager",
     "Built-in browser profiles",
     "avatar-default-symbolic"),
    ("extensions", "Extensions",
     "Custom actions installed from .webstudio files",
     "application-x-addon-symbolic"),
    ("recorder", "Recorder",
     "Browser recorder action filters",
     "media-record-symbolic"),
    ("shortcuts", "Keyboard Shortcuts",
     "Keys for common actions",
     "input-keyboard-symbolic"),
    ("about", "About",
     "Version and application information",
     "help-about-symbolic"),
)

__all__ = ["DEFAULT_DESTINATION", "DESTINATIONS"]
