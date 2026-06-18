# -*- coding: utf-8 -*-
"""Shared WebKit, Selenium and WebDriver key-code definitions."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

try:
    gi.require_version("WebKit", "6.0")
    HAS_WEBKIT = True
except (ValueError, ImportError):
    HAS_WEBKIT = False

from gi.repository import GLib

if HAS_WEBKIT:
    from gi.repository import WebKit
else:  # pragma: no cover - keeps the module importable without WebKit
    WebKit = None

try:
    from selenium.common.exceptions import (
        TimeoutException,
        NoSuchElementException,
        StaleElementReferenceException,
        NoAlertPresentException,
        NoSuchFrameException,
        NoSuchWindowException,
        ElementNotInteractableException,
        InvalidSelectorException,
        WebDriverException,
    )
except ImportError:
    from webstudio.browser.external.shims import (
        TimeoutException,
        NoSuchElementException,
        StaleElementReferenceException,
        NoAlertPresentException,
        NoSuchFrameException,
        NoSuchWindowException,
        ElementNotInteractableException,
        InvalidSelectorException,
        WebDriverException,
    )

from webstudio.browser.config import (
    BROWSER_LABEL, BROWSER_NAME, BROWSER_TYPE, is_builtin_config,
)


JOB_TIMEOUT = 30.0        # one bridge round trip (JS, snapshot, cookies, ...)
NAV_TIMEOUT = 30.0        # waiting for a page load to finish
DIALOG_GRACE_MS = 700     # how often an unanswered dialog gets re-checked
DIALOG_MAX_HOLD_MS = 6000 # never hold an unhandled dialog longer than this
ALERT_TTL_S = 5.0         # keep answered dialogs visible to late Accept/Dismiss actions
_KEY_TABLE = {
    "\ue001": ("special", "Cancel", "", 3),
    "\ue002": ("special", "Backspace", "Backspace", 8),
    "\ue003": ("special", "Tab", "Tab", 9),
    "\ue004": ("special", "Clear", "Clear", 12),
    "\ue005": ("special", "Enter", "Enter", 13),
    "\ue006": ("special", "Enter", "Enter", 13),
    "\ue007": ("modifier", "Shift", "ShiftLeft", 16),
    "\ue008": ("modifier", "Control", "ControlLeft", 17),
    "\ue009": ("modifier", "Alt", "AltLeft", 18),
    "\ue00a": ("special", "Pause", "Pause", 19),
    "\ue00b": ("special", "Escape", "Escape", 27),
    "\ue00c": ("text", " ", "Space", 32),
    "\ue00d": ("special", "PageUp", "PageUp", 33),
    "\ue00e": ("special", "PageDown", "PageDown", 34),
    "\ue00f": ("special", "End", "End", 35),
    "\ue010": ("special", "Home", "Home", 36),
    "\ue011": ("special", "ArrowLeft", "ArrowLeft", 37),
    "\ue012": ("special", "ArrowUp", "ArrowUp", 38),
    "\ue013": ("special", "ArrowRight", "ArrowRight", 39),
    "\ue014": ("special", "ArrowDown", "ArrowDown", 40),
    "\ue015": ("special", "Insert", "Insert", 45),
    "\ue016": ("special", "Delete", "Delete", 46),
    "\ue017": ("special", ";", "Semicolon", 186),
    "\ue018": ("special", "=", "Equal", 187),
    "\ue02a": ("special", "*", "NumpadMultiply", 106),
    "\ue02b": ("special", "+", "NumpadAdd", 107),
    "\ue02c": ("special", "Separator", "NumpadSeparator", 108),
    "\ue02d": ("special", "-", "NumpadSubtract", 109),
    "\ue02e": ("special", ".", "NumpadDecimal", 110),
    "\ue02f": ("special", "/", "NumpadDivide", 111),
    "\ue03d": ("modifier", "Meta", "MetaLeft", 91),
    "\ue040": ("special", "ZenkakuHankaku", "", 243),
}
for _n in range(10):  # NUMPAD0..NUMPAD9
    _KEY_TABLE[chr(0xe019 + _n)] = ("special", str(_n), "Numpad%d" % _n, 96 + _n)
for _n in range(12):  # F1..F12
    _KEY_TABLE[chr(0xe031 + _n)] = ("special", "F%d" % (_n + 1), "F%d" % (_n + 1), 112 + _n)
_MOD_FLAGS = {"Shift": "shift", "Control": "ctrl", "Alt": "alt", "Meta": "meta"}
_MOD_PUA = {"shift": "\ue007", "ctrl": "\ue008", "alt": "\ue009", "meta": "\ue03d"}
_FLAG_KEYS = {
    "shift": ("Shift", "ShiftLeft", 16),
    "ctrl": ("Control", "ControlLeft", 17),
    "alt": ("Alt", "AltLeft", 18),
    "meta": ("Meta", "MetaLeft", 91),
}
_CLICK_SEQ = ["pointerover", "mouseover", "pointermove", "mousemove",
              "pointerdown", "mousedown", "pointerup", "mouseup", "click"]
_HOVER_SEQ = ["pointerover", "mouseover", "pointermove", "mousemove"]
_CONTEXT_SEQ = ["pointerover", "mouseover", "pointermove", "mousemove",
                "pointerdown", "mousedown", "pointerup", "mouseup", "contextmenu"]
