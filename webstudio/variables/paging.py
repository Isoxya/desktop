# -*- coding: utf-8 -*-
"""Pure helpers for showing a large list or dictionary one page at a time.

The variable sidebar and the add/edit dialog both build widget rows per item.
A large container must not create every row up front, but items that were never
shown still have to survive an edit.  These helpers keep that split testable
without a GTK display.
"""


def page_slice(items, start, page_size):
    """Return ``(page, next_start)`` for the page beginning at *start*."""
    start = max(0, min(start, len(items)))
    end = len(items) if page_size <= 0 else min(len(items), start + page_size)
    return items[start:end], end


# A nested container this big is closed when first shown; opening it would
# otherwise build a row for every child at once.
LARGE_CONTAINER = 50


def should_collapse_container(value, first_render,
                              large_container=LARGE_CONTAINER):
    """Whether a container should start collapsed the first time it is seen."""
    if not isinstance(value, (dict, list)):
        return False
    return first_render or len(value) >= large_container


def merge_list_page(parsed, unloaded):
    """Loaded/edited rows first, then items that were never materialized."""
    return list(parsed) + list(unloaded)


def merge_dict_page(parsed, unloaded):
    """Keep unloaded pairs unless an edited/new row already used the key."""
    merged = dict(parsed)
    for key, value in unloaded:
        merged.setdefault(str(key), value)
    return merged
