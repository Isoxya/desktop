# -*- coding: utf-8 -*-
"""The page identity an AI run expects to keep.

This is not run ownership.  AI runs use the editor's existing run state; this
token only lets the editor notice that the user changed the tab, URL, or frame
while the assistant was working.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class PageToken:
    """The page identity an AI run expects to keep."""

    url: str = ""
    tab: str = ""
    frame: str = ""

    def matches(self, url=None, tab=None, frame=None):
        if self.url and str(url or "") != self.url:
            return False
        if self.tab and str(tab or "") != self.tab:
            return False
        if self.frame and str(frame or "") != self.frame:
            return False
        return True
