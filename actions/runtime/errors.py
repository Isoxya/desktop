# -*- coding: utf-8 -*-
"""What an action handler returns besides ordinary success."""

from enum import Enum


class ControlFlow(Enum):
    """A non-local effect requested by an action."""

    BREAK = "break"
    STOP = "stop"
