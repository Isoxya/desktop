# -*- coding: utf-8 -*-
"""Coalesce the UI refresh and save work of a command batch.

The command engine stays headless: a target may implement
``begin_command_batch()`` and ``end_command_batch()`` to defer
``command_changed()`` until the whole batch has been applied.  Targets that do
not support batching keep their old per-command behavior.
"""

from contextlib import contextmanager


@contextmanager
def command_batch(target):
    """Group commands so the target rebuilds and saves only once."""
    begin = getattr(target, "begin_command_batch", None)
    end = getattr(target, "end_command_batch", None)
    if not callable(begin) or not callable(end):
        yield
        return

    begin()
    try:
        yield
    finally:
        end()


def supports_command_batch(target):
    """Whether a target can defer its command-changed work."""
    return callable(getattr(target, "begin_command_batch", None)) and callable(
        getattr(target, "end_command_batch", None))
