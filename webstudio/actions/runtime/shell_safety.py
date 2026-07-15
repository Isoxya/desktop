# -*- coding: utf-8 -*-
"""Old shell actions and their now-explicit shell mode.

New actions use an argument list.  A project written before that change did
not have a ``shell`` setting, so a command that clearly needs the shell is
migrated to ``shell=True`` instead of silently changing what it does.
"""

import re


_SHELL_SYNTAX = re.compile(r"[|&;<>$`*?()\n]")
_SHELL_COMMANDS = frozenset({
    ".", "alias", "cd", "eval", "exec", "export", "fg", "bg", "jobs",
    "read", "set", "source", "trap", "umask", "unset", "wait",
})


def looks_like_shell(command):
    """Whether an old command needs the shell to keep its meaning."""
    text = str(command or "")
    if _SHELL_SYNTAX.search(text):
        return True
    words = text.strip().split(None, 1)
    return bool(words and words[0] in _SHELL_COMMANDS)
