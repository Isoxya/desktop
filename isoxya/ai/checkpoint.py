# -*- coding: utf-8 -*-
"""How an AI checkpoint reaches the disk.

The agent streams text and changes its run state while the user watches.  A
checkpoint has to be durable enough to resume after a crash, but it must not
rewrite the whole project on the UI thread for every token.  This module keeps
the policy small and headless so the UI mixin only has to carry it out.
"""

CHECKPOINT_INTERVAL_SECONDS = 1.0


def checkpoint_due(force, now, last, interval=CHECKPOINT_INTERVAL_SECONDS):
    """Whether a streaming checkpoint is due.

    Forced checkpoints always run; ordinary streaming checkpoints are limited
    to one per ``interval`` seconds.
    """
    if force:
        return True
    try:
        return float(now) - float(last) >= float(interval)
    except (TypeError, ValueError):
        return True


def checkpoint_mode(force, blocking, has_request_save, has_background_save):
    """Choose ``"sync"``, ``"background"`` or ``"debounced"`` for a checkpoint.

    ``blocking`` is used by close, where the window may be destroyed before a
    worker finishes.  A forced checkpoint starts the worker immediately so a
    run transition is not delayed by the ordinary edit debounce.  A window
    without a save coordinator keeps the old synchronous behaviour.
    """
    if blocking:
        return "sync"
    if force:
        return "background" if has_background_save else "sync"
    return "debounced" if has_request_save else "sync"
