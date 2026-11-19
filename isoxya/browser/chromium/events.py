# -*- coding: utf-8 -*-
"""Backend-neutral browser load-state values."""


class LoadEvent:
    """The subset of load events the browser UI understands.

    The numeric values match WebKitGTK's ``WebKit.LoadEvent`` enum so the
    existing UI can compare signals from either backend without importing
    WebKit.
    """

    STARTED = 0
    REDIRECTED = 1
    COMMITTED = 2
    FINISHED = 3


__all__ = ["LoadEvent"]
