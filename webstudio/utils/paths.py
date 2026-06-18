# -*- coding: utf-8 -*-
"""Folder paths and the natural order of their entries."""

import os

from webstudio.utils.text import natural_sort_key

def looks_like_folder_path(text):
    """Whether a string is unmistakably a path, not ordinary text.

    Only absolute paths and explicitly relative paths are treated this way.
    A bare word such as ``and/or`` must keep its old character indexing.
    """
    return (
        os.path.isabs(text)
        or text.startswith(("~", "./", "../", ".\\", "..\\"))
    )


def folder_entries(folder):
    """The child paths of a folder, in natural name order."""
    path = os.fspath(folder)
    names = os.listdir(path)
    names.sort(key=natural_sort_key)
    return [os.path.join(path, name) for name in names]


def folder_entry(folder, index):
    """One child path of a folder, using the same order as ``folder_entries``."""
    entries = folder_entries(folder)
    try:
        return entries[index]
    except IndexError:
        raise IndexError(
            f"Index {index} out of range (folder has {len(entries)} items)"
        ) from None
