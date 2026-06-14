# -*- coding: utf-8 -*-
"""Raise the error currently being handled by a Catch block."""

from webstudio.actions.registry import action
from webstudio.actions.spec import ActionSpec

SPEC = ActionSpec(
    "Rethrow", "Logic & Control Flow",
    "Raise the error currently being handled by a Catch block so an outer "
    "Catch or the run can handle it.",
    (),
    catalog_summary="Rethrow the current error",
    notes="Use it inside a Catch Block or any nested block inside that "
          "Catch; a nested Try block inherits the caught error. It raises "
          "the same structured error, preserving its message, code, and "
          "details, so an outer Catch sees the original failure. Outside a "
          "Catch it fails immediately with an error instead of doing "
          "nothing. Use it when a handler must log or partially recover and "
          "then let the caller decide what to do.",
)


def _rethrow(ctx):
    error = ctx.caught_error
    if error is None:
        raise RuntimeError("Rethrow used outside a Catch Block.")
    raise error


ACTION = action(SPEC, run=_rethrow)
