# -*- coding: utf-8 -*-
"""What a command handler returns.

Most commands only have something to say.  An execute command also has a
prepared run request for the caller to start after the command has succeeded.
The run request stays plain data so the headless command engine does not need
to know about the UI or the AI runtime.
"""

from dataclasses import dataclass


@dataclass
class CommandOutcome:
    """A command's message plus an optional request to start a run."""

    message: str = ""
    run_request: dict | None = None

    def __str__(self):
        return self.message
