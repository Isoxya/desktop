# -*- coding: utf-8 -*-
"""Finding and truncating messages in the saved conversation.

Editing or deleting a message must also remove everything that came after it.
The operations live here, free of GTK, so the rule can be tested directly and
cannot drift between the two menu actions.
"""


def message_index(messages, message):
    """The position of ``message`` in ``messages``, found by identity."""
    for position, entry in enumerate(messages or []):
        if entry is message:
            return position
    return None


def truncate_messages(messages, message, include=False):
    """Remove ``message`` (when ``include``) and everything after it.

    Returns the number of removed entries.  A message that is not in the list
    changes nothing, which keeps a stale menu action harmless.
    """
    if messages is None:
        return 0
    index = message_index(messages, message)
    if index is None:
        return 0
    start = index if include else index + 1
    removed = len(messages) - start
    if removed > 0:
        del messages[start:]
    return max(0, removed)
