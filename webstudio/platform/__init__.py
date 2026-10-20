# -*- coding: utf-8 -*-
"""Platform abstractions.

Everything in this package is GTK-free.  Linux keeps its XDG/libsecret/portal
behavior; Windows uses the helpers here.
"""

from webstudio.platform import capabilities, notifications, paths, process, secrets

__all__ = ["capabilities", "notifications", "paths", "process", "secrets"]
