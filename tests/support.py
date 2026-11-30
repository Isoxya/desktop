# -*- coding: utf-8 -*-
"""Shared helpers for the characterization tests.

The tests are deliberately written with the standard library's ``unittest`` so
they run with ``python -m unittest`` on a machine that has no pytest installed.
pytest collects them unchanged.
"""

import ast
import os
import unittest
from pathlib import Path

from isoxya.settings.defaults import (
    DEFAULT_EXECUTION_CONFIG, DEFAULT_PROJECT_CONFIG,
)

# A config covering both scopes, for tests that need a full WebDriver template.
DEFAULT_WEBDRIVER_CONFIG = {**DEFAULT_PROJECT_CONFIG, **DEFAULT_EXECUTION_CONFIG}

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKAGE_ROOT = REPO_ROOT / "isoxya"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
SNAPSHOTS = Path(__file__).resolve().parent / "snapshots"


def python_files():
    """Every source file of the application, in a stable order."""
    return sorted(
        path for path in PACKAGE_ROOT.rglob("*.py")
        if "__pycache__" not in path.parts
    )


def relative_path(path):
    """A source path as ``isoxya/...`` with forward slashes."""
    return Path(path).resolve().relative_to(REPO_ROOT).as_posix()


def module_name(path):
    """The dotted module name of a source file."""
    relative = Path(path).resolve().relative_to(REPO_ROOT)
    parts = list(relative.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


# Files that may touch GTK/WebKit today.  Every entry should eventually move
# into a ui/ package; the list must only shrink.
GTK_ALLOWED = (
    "isoxya/main.py",
    "isoxya/ui/",
    "isoxya/browser/builtin/",
    "isoxya/ai/browser/",
    "isoxya/browser/headless.py",
    "isoxya/browser/cef2gtk/",
    "isoxya/browser/cdp/",
    "isoxya/browser/driver_helpers.py",
    # Target locations, so a file that moves does not have to be re-added here.
    "isoxya/ui/editor/dialogs/",
    "isoxya/ui/variables/",
    "isoxya/ui/ai/",
    "isoxya/ui/browser/",
    "isoxya/ui/settings/",
    "isoxya/ui/projects/",
    "isoxya/ui/palette/",
    "isoxya/ui/shell/window.py",
)

# Domain action modules must not depend on a browser or an AI provider at
# import time.  These two are the current exceptions; both disappear in
# Phase 2 when the registry and the interpreter are split.
ACTION_BROWSER_ALLOWED = {
    "isoxya/actions/constants.py",  # AI provider names are read lazily
}

UI_IMPORT_ROOTS = (
    "isoxya.ui",
    "isoxya.ui.palette",
    "isoxya.ui.editor.dialogs",
    "isoxya.ui.variables",
    "isoxya.ui.ai",
    "isoxya.ui.browser",
    "isoxya.ui.settings",
    "isoxya.ui.projects",
)


def is_gtk_allowed(relative):
    return any(
        relative == allowed or relative.startswith(allowed)
        for allowed in GTK_ALLOWED
    )


def imported_modules(path):
    """Every module named by an import in the file, including nested ones."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"), filename=str(path))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def module_level_imports(path):
    """Only the imports that run when the module itself is imported."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"), filename=str(path))
    names = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def imports_prefix(names, prefix):
    return any(name == prefix or name.startswith(prefix + ".") for name in names)


# --------------------------------------------------------------------------- #
# Opt-in GTK tests
# --------------------------------------------------------------------------- #

def gtk_tests_enabled():
    return os.environ.get("ISOXYA_GTK_TESTS") == "1"


def gtk_available():
    """Whether a real GTK stack can be imported on this machine.

    The import happens lazily inside ``gtk_tests_enabled`` so a headless run
    never loads ``gi`` at all.  Some displays expose a broken override stack;
    that is a skip, not a failure.
    """
    if not gtk_tests_enabled():
        return False
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, Gtk  # noqa: F401
        return True
    except Exception:
        return False


def require_gtk(test):
    """Mark a test as an opt-in GTK test that skips cleanly without GTK."""
    return unittest.skipUnless(
        gtk_available(),
        "set ISOXYA_GTK_TESTS=1 where GTK 4 and libadwaita are installed",
    )(test)


# --------------------------------------------------------------------------- #
# Headless regression helpers
# --------------------------------------------------------------------------- #

class _RecordingToast:
    def __init__(self, text):
        self.text = text


class RecordingToastOverlay:
    """Stand-in for ``Adw.ToastOverlay`` that keeps every toast title."""

    def __init__(self):
        self.toasts = []

    def add_toast(self, toast):
        title = getattr(toast, "text", None)
        if title is None:
            title = getattr(toast, "props", None)
            title = getattr(title, "title", None) if title else None
        self.toasts.append(title)

    @property
    def messages(self):
        return [str(item) for item in self.toasts]


def make_toast(text):
    """A toast object the recorder understands without importing Adw."""
    return _RecordingToast(text)


def make_action(name, action_id=None, children=None, **values):
    """A minimal action dictionary for headless command/runtime tests."""
    action = {"name": name}
    if action_id is not None:
        action["id"] = action_id
    if children is not None:
        action["children"] = children
    action.update(values)
    return action


class FakeParentWindow:
    """The small slice of the main window that headless UI code touches."""

    def __init__(self, **attributes):
        self.toast_overlay = RecordingToastOverlay()
        self.is_running = False
        self.actions = []
        self.variables = {}
        self.variables_webdriver = {}
        self.project_config = {}
        self.subflows = []
        self.undo_stack = []
        for key, value in attributes.items():
            setattr(self, key, value)
