# -*- coding: utf-8 -*-
"""What an action handler returns besides ordinary success."""

from dataclasses import dataclass
from enum import Enum
from typing import Any


class ControlFlow(Enum):
    """A non-local effect requested by an action."""

    BREAK = "break"
    CONTINUE = "continue"
    STOP = "stop"
    RETURN = "return"


@dataclass(frozen=True)
class FlowResult:
    """A control-flow request together with the value it carries.

    Most requests carry no value.  ``RETURN`` carries the value a subflow
    hands back to its caller.
    """

    kind: ControlFlow
    value: Any = None

