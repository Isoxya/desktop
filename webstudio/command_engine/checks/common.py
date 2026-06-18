# -*- coding: utf-8 -*-
"""Small questions the readiness checks ask about a project."""

from webstudio.command_engine.language import provided_settings


def settings_of(command, provided):
    """The action settings among the values a line provided."""
    return provided_settings(command, provided)


def project_is_locked(project):
    """Whether the project is currently locked against edits."""
    checker = getattr(project, "edits_locked", None)
    if callable(checker):
        return bool(checker())
    state = getattr(project, "project_locked", None)
    if state is None:
        state = getattr(project, "locked", False)
    return bool(state)
