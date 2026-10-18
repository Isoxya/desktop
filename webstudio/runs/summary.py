# -*- coding: utf-8 -*-
"""A few words about every run that is going, for a notification."""

from dataclasses import dataclass

from webstudio.runs.status import KIND_ATTENTION, KIND_PROMPT, describe


@dataclass(frozen=True)
class RunsSummary:
    working: int = 0
    attention: int = 0

    @property
    def total(self):
        return self.working + self.attention

    def text(self):
        """``2 flows running``, ``1 flow needs your attention`` or both; empty
        when nothing is going."""
        parts = []
        if self.working:
            parts.append(f"{self.working} "
                         f"{'flow' if self.working == 1 else 'flows'} running")
        if self.attention:
            noun = "flow needs" if self.attention == 1 else "flows need"
            parts.append(f"{self.attention} {noun} your attention")
        return ", ".join(parts)


def summarize(sessions):
    """Count the runs that still hold a browser, split by whether they are
    working or waiting for the user."""
    working = attention = 0
    for session in sessions:
        if not session.active:
            continue
        if describe(session).kind in (KIND_ATTENTION, KIND_PROMPT):
            attention += 1
        else:
            working += 1
    return RunsSummary(working, attention)
