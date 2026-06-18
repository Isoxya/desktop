# -*- coding: utf-8 -*-
"""Shared names, glyphs and small helpers for the AI chat view."""

from gi.repository import Gtk, Gdk


class AICommonMixin:
    """Names, avatars, icons and cursor helpers shared by the chat mixins."""

    AI_NAMES = {"user": "User", "assistant": "AI", "tool": "Tool"}

    AI_AVATARS = {
        "user": "avatar-default-symbolic",
        "assistant": "starred-symbolic",
        "tool": "utilities-terminal-symbolic",
    }

    AI_TOOL_FALLBACK_ICON = "system-run-symbolic"

    AI_TOOL_STATUS = {
        "pending": "Queued",
        "awaiting_approval": "Waiting for approval",
        "awaiting_answer": "Waiting for answer",
        "running": "Running…",
        "done": "Done",
        "error": "Failed",
        "denied": "Denied",
        "cancelled": "Cancelled",
    }

    AI_INTERRUPTED_TOOL_TEXT = (
        "The app stopped while this tool was running. It may have partially "
        "applied. Inspect the project and continue safely; do not repeat a "
        "change that is already present.")

    AI_INTERRUPTED_BROWSER_TEXT = (
        "The app stopped while this browser tool was running. It may have "
        "partially applied. Check the browser and the current page before "
        "repeating the action; do not repeat a change that is already there.")

    AI_SEND_ICONS = ("paper-plane-symbolic", "send-to-symbolic")

    AI_MODE_ICONS = {
        "build": (
            "applications-engineering-symbolic",
            "preferences-system-symbolic",
            "system-run-symbolic",
        ),
        "agent": (
            "web-browser-symbolic",
            "globe-symbolic",
            "network-workgroup-symbolic",
        ),
    }

    @classmethod
    def _ai_send_icon(cls):
        """The name of the glyph that sends the message."""
        try:
            theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        except Exception:
            return cls.AI_SEND_ICONS[-1]
        for name in cls.AI_SEND_ICONS:
            if theme.has_icon(name):
                return name
        return "document-send-symbolic"

    @classmethod
    def _ai_mode_icon(cls, mode):
        """The glyph for a mode, with a fallback for the current theme."""
        names = cls.AI_MODE_ICONS.get(
            mode, cls.AI_MODE_ICONS["build"])
        try:
            theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        except Exception:
            return names[-1]
        for name in names:
            if theme.has_icon(name):
                return name
        return names[-1]

    @classmethod
    def _ai_avatar_icon(cls, role):
        """The avatar glyph for a role, with a fallback for the tool mark."""
        name = cls.AI_AVATARS.get(role, "starred-symbolic")
        try:
            theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        except Exception:
            return name
        if theme.has_icon(name):
            return name
        if role == "tool":
            return cls.AI_TOOL_FALLBACK_ICON
        return name

    @staticmethod
    def _ai_set_text_cursor(widget):
        """Give a widget the cursor that says that text goes in here."""
        try:
            cursor = Gdk.Cursor.new_from_name("text", None)
        except Exception:
            return
        if cursor is not None:
            widget.set_cursor(cursor)
