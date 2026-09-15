# -*- coding: utf-8 -*-
"""Build the documentation shown by every action editor.

The dialog renders these entries inside its Documentation expander.  Keeping
the collection here makes it easy to check that every action's notes and
setting help land in one place, without importing GTK to test it.
"""


def _entries(params):
    entries = []
    for param in params:
        text = param.help or param.placeholder
        if text:
            entries.append((param.label, text))
    return entries


def documentation_entries(spec):
    """Return ``(title, text)`` pairs for one action's own documentation."""
    entries = []
    if spec.notes:
        entries.append(("Overview", spec.notes))
    entries.extend(
        _entries(
            param for param in spec.params_with_retry
            if param.section != "Retry"))
    return entries


def retry_documentation_entries(spec):
    """Return the shared retry settings' documentation."""
    return _entries(
        param for param in spec.params_with_retry
        if param.section == "Retry")
