# -*- coding: utf-8 -*-
"""Readiness checks, by the name a command definition gives."""

from webstudio.command_engine.checks import (
    actions, edit, settings, subflows, variables,
)

CHECKS = {
    **actions.CHECKS,
    **variables.CHECKS,
    **edit.CHECKS,
    **settings.CHECKS,
    **subflows.CHECKS,
}

__all__ = ["CHECKS"]
