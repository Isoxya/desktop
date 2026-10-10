# -*- coding: utf-8 -*-
"""How an action's name is shown to a person.

An action is stored and searched by its identifier (``Open_URL``), but the
dialogs show it the way a sentence would (``Open URL``).
"""


def action_title(name):
    """The readable form of an action identifier.

    An action an extension provides has a title of its own.
    """
    from webstudio.actions.registry import display_title

    return display_title(name) or " ".join(
        str(name or "").replace("_", " ").split())


def matches(query, *texts):
    """Whether every word of ``query`` appears in one of ``texts``.

    The identifier and its readable form are both searched, so ``set var``,
    ``set_var`` and ``Set Variable`` all find ``Set_Variable``.
    """
    words = str(query or "").lower().replace("_", " ").split()
    if not words:
        return True
    haystack = " ".join(
        str(text or "").lower().replace("_", " ") for text in texts)
    return all(word in haystack for word in words)
