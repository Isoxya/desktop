# -*- coding: utf-8 -*-
"""Shared names, glyphs and small helpers for the AI chat view."""

from gi.repository import Gdk

from isoxya.ui.icons import Icon


class AICommonMixin:
    """Names, avatars, icons and cursor helpers shared by the chat mixins."""

    AI_AVATARS = {
        "user": Icon.PROFILE,
        "assistant": Icon.AI_ASSISTANT,
        "tool": Icon.AI_TOOL,
    }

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

    AI_MODE_ICONS = {
        "build": Icon.BUILD,
        "agent": Icon.BROWSER,
    }

    @classmethod
    def _ai_send_icon(cls):
        """The glyph that sends the message."""
        return Icon.SEND

    @classmethod
    def _ai_mode_icon(cls, mode):
        """The glyph for a mode."""
        return cls.AI_MODE_ICONS.get(mode, Icon.BUILD)

    @classmethod
    def _ai_avatar_icon(cls, role):
        """The avatar glyph for a role."""
        return cls.AI_AVATARS.get(role, Icon.AI_ASSISTANT)

    @staticmethod
    def _ai_set_text_cursor(widget):
        """Give a widget the cursor that says that text goes in here."""
        try:
            cursor = Gdk.Cursor.new_from_name("text", None)
        except Exception:
            return
        if cursor is not None:
            widget.set_cursor(cursor)


def prepare_calls_on_main(owner, calls, run_id):
    """Queue tool-call preparation on the owner's main-loop helper."""
    owner._ai_call_main(
        lambda: owner._ai_prepare_tool_calls(calls, run_id))
