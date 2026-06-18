# -*- coding: utf-8 -*-
"""What identifies the built-in browser.

These constants are shared by the WebKit driver, the profile library and the
settings UI.  They live here rather than in ``builtin`` so ``profiles`` no
longer has to import the WebKit module (and a GTK stack) just to name a token.
"""

BROWSER_LABEL = "Built-in Browser"
BROWSER_NAME = "Builtin"
BROWSER_TYPE = "builtin"

# Token of the built-in browser in profile file names and settings.
BUILTIN_TOKEN = "webstudio"


def is_builtin_config(config):
    """True when the webdriver config selects the embedded browser."""
    if not isinstance(config, dict):
        return False
    if str(config.get("browser_type", "")).strip().lower() == BROWSER_TYPE:
        return True
    return str(config.get("browser", "")).strip().lower() == BROWSER_NAME.lower()
