# -*- coding: utf-8 -*-
"""What each command does, by command id."""

from isoxya.command_engine.handlers import (
    actions, edit, run, settings, subflows, variables,
)

HANDLERS = {
    **actions.HANDLERS,
    **variables.HANDLERS,
    **edit.HANDLERS,
    **settings.HANDLERS,
    **subflows.HANDLERS,
    **run.HANDLERS,
}

__all__ = ["HANDLERS"]
