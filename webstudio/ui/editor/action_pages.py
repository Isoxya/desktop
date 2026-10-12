# -*- coding: utf-8 -*-
"""Paged building of long action lists.

Every row is a tree of GTK widgets, and GTK lays all of them out whether or
not they are on screen, so a project with thousands of actions made every
rebuild (open, undo, run, lock) and every layout pass slow.  A list with more
than a page of rows therefore builds only

* its first ``PAGE_SIZE`` rows (more as the user asks for them or scrolls),
* its last ``TAIL_SIZE`` rows, so an action added at the end is visible, and
* a pager row between the two that says how many are hidden.

A list that fits in a page and a tail is built completely, as before.  The
hidden rows are plain data in the project; only their widgets are missing.
"""

from gi.repository import GLib, Gtk

PAGE_SIZE = 100
TAIL_SIZE = 30


class ListPage:
    """What is built of one long action list.

    Rows ``[0, prefix)`` and ``[tail_start, len)`` are built; the rows in
    between are hidden behind ``pager``.
    """

    def __init__(self, action_list, container, level, owner_id,
                 prefix, tail_start, allow_drop=True):
        self.action_list = action_list
        self.container = container
        self.level = level
        self.owner_id = owner_id
        self.prefix = prefix
        self.tail_start = tail_start
        # Library rows are moved back into the flow through the detached
        # panel's own drop surface; their cards must not also accept drops.
        self.allow_drop = allow_drop
        self.pager = None
        self.label = None
        self.more_button = None

    @property
    def hidden(self):
        return max(0, self.tail_start - self.prefix)

    def zone(self, index):
        """Where an existing row at ``index`` is: prefix, gap or tail."""
        if index < self.prefix:
            return "prefix"
        if index >= self.tail_start:
            return "tail"
        return "gap"

    def insert_zone(self, index):
        """Where a row inserted at ``index`` goes.

        Inserting right after the last built prefix row counts as the
        prefix, so "add below" the last visible action shows the new row.
        """
        if index <= self.prefix:
            return "prefix"
        if index >= self.tail_start:
            return "tail"
        return "gap"


def _pages(window):
    pages = getattr(window, "action_pages", None)
    if pages is None:
        pages = {}
        window.action_pages = pages
    return pages


def _limits(window):
    limits = getattr(window, "action_page_limits", None)
    if limits is None:
        limits = {}
        window.action_page_limits = limits
    return limits


def reset_pages(window):
    """Forget what is built; called whenever the list is rebuilt."""
    window.action_pages = {}


def reset_limits(window):
    """Forget how far each list was revealed, for a different project."""
    window.action_page_limits = {}


def page_for(window, action_list):
    return _pages(window).get(id(action_list))


def page_of_widget(window, widget):
    """The page whose container holds the built row ``widget``."""
    parent = widget.get_parent()
    if isinstance(parent, Gtk.ListBoxRow):
        parent = parent.get_parent()
    for page in _pages(window).values():
        if page.container is parent:
            return page
    return None


def forget_page(window, action_list):
    _pages(window).pop(id(action_list), None)


def insert_before(container, anchor, widget):
    """Insert ``widget`` into ``container`` just before ``anchor``."""
    if isinstance(container, Gtk.ListBox):
        # Gtk.ListBox wraps plain children in Gtk.ListBoxRow, so a widget
        # stored for a row is the row's child rather than the row itself.
        anchor_row = anchor
        parent = anchor.get_parent() if anchor is not None else None
        if (isinstance(parent, Gtk.ListBoxRow)
                and parent.get_parent() is container):
            anchor_row = parent
        position = 0
        child = container.get_first_child()
        while child is not None and child is not anchor_row:
            position += 1
            child = child.get_next_sibling()
        container.insert(widget, position)
        return
    previous = anchor.get_prev_sibling() if anchor is not None else None
    if previous is not None:
        container.insert_child_after(widget, previous)
    else:
        container.prepend(widget)


def insert_all_before(container, anchor, widgets):
    """Insert ``widgets`` in order just before ``anchor``.

    Finding the position of ``anchor`` in a Gtk.ListBox walks every row, so it
    is done once for the whole batch instead of once per widget.
    """
    if not widgets:
        return
    if isinstance(container, Gtk.ListBox):
        anchor_row = anchor
        parent = anchor.get_parent() if anchor is not None else None
        if (isinstance(parent, Gtk.ListBoxRow)
                and parent.get_parent() is container):
            anchor_row = parent
        position = 0
        child = container.get_first_child()
        while child is not None and child is not anchor_row:
            position += 1
            child = child.get_next_sibling()
        for widget in widgets:
            container.insert(widget, position)
            position += 1
        return
    previous = anchor.get_prev_sibling() if anchor is not None else None
    for widget in widgets:
        if previous is not None:
            container.insert_child_after(widget, previous)
        else:
            container.prepend(widget)
        previous = widget


def is_before_pager(page, widget):
    """Whether a built row sits in the prefix (before the pager)."""
    node = widget
    parent = node.get_parent()
    if isinstance(parent, Gtk.ListBoxRow):
        node = parent
    pager = page.pager
    pager_node = pager
    if pager is not None and isinstance(pager.get_parent(), Gtk.ListBoxRow):
        pager_node = pager.get_parent()
    node = node.get_next_sibling()
    while node is not None:
        if node is pager_node:
            return True
        node = node.get_next_sibling()
    return False


def build_action_list(window, action_list, container, level, owner_id="",
                      allow_drop=True):
    """Build ``action_list`` into ``container``, paged when it is long."""
    from webstudio.ui.editor.actions import populate_action_level

    total = len(action_list)
    prefix = max(PAGE_SIZE, _limits(window).get(owner_id, PAGE_SIZE))
    if total <= prefix + TAIL_SIZE:
        populate_action_level(
            window, action_list, container, level, owner_id=owner_id,
            allow_drop=allow_drop)
        _pages(window).pop(id(action_list), None)
        return None
    page = ListPage(
        action_list, container, level, owner_id, prefix, total - TAIL_SIZE,
        allow_drop=allow_drop)
    populate_action_level(
        window, action_list, container, level, owner_id=owner_id,
        indices=range(0, page.prefix), allow_drop=allow_drop)
    _add_pager(window, page)
    populate_action_level(
        window, action_list, container, level, owner_id=owner_id,
        indices=range(page.tail_start, total), allow_drop=allow_drop)
    _pages(window)[id(action_list)] = page
    return page


def _add_pager(window, page):
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    box.add_css_class("action-pager")
    box.set_halign(Gtk.Align.CENTER)
    box.set_margin_top(10)
    box.set_margin_bottom(10)
    page.label = Gtk.Label()
    page.label.add_css_class("dim-label")
    box.append(page.label)
    page.more_button = Gtk.Button()
    page.more_button.add_css_class("pill")
    page.more_button.connect(
        "clicked", lambda *_args: load_more(window, page))
    box.append(page.more_button)
    show_all = Gtk.Button(label="Show all")
    show_all.add_css_class("flat")
    show_all.set_tooltip_text(
        "Build every hidden action. This can take a while for a long list.")
    show_all.connect(
        "clicked", lambda *_args: load_all(window, page))
    box.append(show_all)
    page.pager = box
    page.container.append(box)
    update_pager(page)


def update_pager(page):
    if page.pager is None:
        return
    page.label.set_text(f"{page.hidden:,} more actions are hidden")
    page.more_button.set_label(f"Show {min(PAGE_SIZE, page.hidden):,} more")


def drop_pager(window, page):
    """The list is built completely now: take the pager away."""
    from webstudio.ui.panels.actions import _detach_widget

    if page.pager is not None:
        _detach_widget(page.pager)
        page.pager = None
    _pages(window).pop(id(page.action_list), None)


def load_more(window, page, everything=False):
    """Build the next hidden rows of a list, in front of its pager."""
    from webstudio.ui.editor.actions import populate_action_level

    if page.pager is None or page.hidden <= 0:
        return 0
    count = page.hidden if everything else min(PAGE_SIZE, page.hidden)
    start, stop = page.prefix, page.prefix + count
    staging = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    populate_action_level(
        window, page.action_list, staging, page.level,
        owner_id=page.owner_id, indices=range(start, stop),
        allow_drop=getattr(page, "allow_drop", True))
    built = []
    while True:
        child = staging.get_first_child()
        if child is None:
            break
        staging.remove(child)
        built.append(child)
    insert_all_before(page.container, page.pager, built)
    page.prefix = stop
    _limits(window)[page.owner_id] = stop
    if page.hidden <= 0:
        drop_pager(window, page)
    else:
        update_pager(page)
    return count


def load_all(window, page):
    """Build every hidden row, a page at a time so the window stays usable."""
    if getattr(page, "loading_all", False):
        return
    page.loading_all = True
    if page.more_button is not None:
        page.more_button.set_sensitive(False)

    def step():
        if page.pager is None or page.hidden <= 0:
            page.loading_all = False
            return False
        load_more(window, page)
        if page.pager is None or page.hidden <= 0:
            page.loading_all = False
            return False
        return True

    GLib.idle_add(step, priority=GLib.PRIORITY_LOW)


def ensure_row_built(window, action_list, index):
    """Build hidden rows up to ``index``; False when it cannot be built."""
    page = page_for(window, action_list)
    guard = 0
    while (page is not None and page.zone(index) == "gap"
           and guard < 10000):
        if not load_more(window, page):
            return False
        guard += 1
        page = page_for(window, action_list)
    return True


def covering_limit(window, action_obj):
    """Make the lists on the way to ``action_obj`` build its row."""
    path = _path_to(getattr(window, "actions", []), action_obj, "")
    if not path:
        return
    limits = _limits(window)
    for owner_id, index in path:
        limits[owner_id] = max(limits.get(owner_id, PAGE_SIZE), index + 1)


def _path_to(items, target, owner_id):
    for index, action_obj in enumerate(items or []):
        if action_obj is target:
            return [(owner_id, index)]
        children = action_obj.get("children")
        if isinstance(children, list):
            inner = _path_to(
                children, target, str(action_obj.get("id") or ""))
            if inner is not None:
                return [(owner_id, index)] + inner
    return None
