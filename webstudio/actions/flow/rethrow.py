# -*- coding: utf-8 -*-
"""Raise the error currently being handled by a Catch block."""

from webstudio.actions.registry import action
from webstudio.actions.spec import ActionSpec

SPEC = ActionSpec(
    "Rethrow", "Logic & Control Flow",
    "Raise the caught error again",
    (),
    catalog_summary="Rethrow the current error",
    notes="Only valid inside a Catch Block.",
)


def _rethrow(ctx):
    error = ctx.caught_error
    if error is None:
        raise RuntimeError("Rethrow used outside a Catch Block.")
    raise error


ACTION = action(SPEC, run=_rethrow)
