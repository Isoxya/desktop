# -*- coding: utf-8 -*-
"""The Settings window's sidebar, in display order.

Kept headless so the order, icons, and default page can be tested without a
GTK display.  Each entry is ``(id, title, subtitle, icon_name)``.
"""

from webstudio.icon_names import Icon

DEFAULT_DESTINATION = "preferences"

DESTINATIONS = (
    ("preferences", "Preferences",
     "Execution, variables and debugging defaults",
     Icon.APP_SETTINGS),
    ("ai_settings", "AI Settings",
     "Provider, model and request options",
     Icon.AI),
    ("profile_manager", "Profile Manager",
     "Built-in browser profiles",
     Icon.PROFILE_MANAGER),
    ("extensions", "Extensions",
     "Custom actions installed from .webstudio files",
     Icon.EXTENSIONS),
    ("recorder", "Recorder",
     "Browser recorder action filters",
     Icon.RECORD),
    ("shortcuts", "Keyboard Shortcuts",
     "Keys for common actions",
     Icon.SHORTCUTS),
    ("about", "About",
     "Version and application information",
     Icon.ABOUT),
)

__all__ = ["DEFAULT_DESTINATION", "DESTINATIONS"]
