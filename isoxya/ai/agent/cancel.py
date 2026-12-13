# -*- coding: utf-8 -*-
"""The cancellation signal shared by the agent loop and its UI callbacks."""


class AgentCancelled(Exception):
    """Raised when the user stops the agent while it is working."""
