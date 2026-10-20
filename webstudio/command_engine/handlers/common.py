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


def confirm_transient_reuse(target, before_actions, after_actions=None):
    """Ask before an edit gives a transient value a second reader.

    ``after_actions`` is the proposed tree; it defaults to the live one.
    Returns False when the user keeps the value transient, in which case the
    caller must not commit its change.  Accepting promotes the value through
    the ordinary ``variables/promote`` command, so the change is undoable and
    appears in command history like any other edit.
    """
    from webstudio.variables import library
    registry = getattr(target, "variable_meta", None) or []
    if not registry:
        registry = library.reconcile(
            before_actions, [], getattr(target, "variables", None) or {})
    actions = target.actions if after_actions is None else after_actions
    names = library.names_needing_promotion(
        registry, before_actions, actions)
    if not names:
        return True
    confirm = getattr(target, "confirm_transient_reuse", None)
    if not callable(confirm):
        # Headless command targets have no one to ask.  The library still
        # marks the value for promotion, so the UI can ask next time.
        return True
    if not confirm(names):
        return False
    from webstudio.command_engine.builders import variable_promote_command
    from webstudio.command_engine.engine import carry_out
    for name in names:
        carry_out(target, variable_promote_command(name))
    return True


__all__ = [
    "arguments", "check_action_settings", "confirm_transient_reuse", "guard",
    "no_arguments", "settings_only", "words_only",
]
