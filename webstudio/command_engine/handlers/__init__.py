# -*- coding: utf-8 -*-
"""What each command does, by command id."""

from webstudio.command_engine.handlers import (
    actions, edit, settings, subflows, variables,
)

HANDLERS = {
    **actions.HANDLERS,
    **variables.HANDLERS,
    **edit.HANDLERS,
    **settings.HANDLERS,
    **subflows.HANDLERS,
}

__all__ = ["HANDLERS"]
