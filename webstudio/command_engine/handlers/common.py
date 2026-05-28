# -*- coding: utf-8 -*-
"""Argument reading and guards shared by the command handlers."""

from webstudio.command_engine.checks.actions import check_action_settings
from webstudio.command_engine.language import (
    CommandError, pairs, split_arguments, words,
)


def arguments(tail):
    """The words and settings a command tail holds."""
    items = split_arguments(tail)
    return words(items), pairs(items)


def settings_only(tail):
    """The settings a line gives, refusing plain words."""
    named, settings = arguments(tail)
    if named:
        raise CommandError(
            f'"{named[0]}" is not a setting: write "key=value".')
    return settings


def words_only(tail, most):
    """The plain words a line gives, refusing more than the command takes."""
    named, settings = arguments(tail)
    if len(named) > most:
        raise CommandError(
            f'"{named[most]}" is not part of this command.')
    return named, settings


def no_arguments(tail, command_name):
    """Refuse words or settings a no-argument command did not ask for."""
    named, settings = arguments(tail)
    if named or settings:
        raise CommandError(
            f"\"{command_name}\" takes no further arguments.")


def guard(target):
    """Refuse to work on a locked project without announcing it twice."""
    if target.edits_locked():
        raise CommandError(
            "This project is locked, so nothing was changed.")


__all__ = [
    "arguments", "check_action_settings", "guard", "no_arguments",
    "settings_only", "words_only",
]
