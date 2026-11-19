# -*- coding: utf-8 -*-
"""The timestamps shared by the browser log and the command history."""

import time


def log_timestamp():
    """The clock prefix used by the browser log."""
    return time.strftime("[%H:%M:%S] ")


def command_timestamp():
    """The shorter clock in a command-history row."""
    return time.strftime("%H:%M:%S")
