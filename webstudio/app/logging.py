# -*- coding: utf-8 -*-
"""The timestamps shared by the execution log and the command history."""

import time


def log_timestamp():
    """The clock prefix used by the execution and browser logs."""
    return time.strftime("[%H:%M:%S] ")


def command_timestamp():
    """The shorter clock in a command-history row."""
    return time.strftime("%H:%M:%S")
