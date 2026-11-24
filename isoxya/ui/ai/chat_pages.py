# -*- coding: utf-8 -*-
"""Paged building of a long AI conversation.

Every message is a row of GTK widgets, and the tool cards of an agent run are
tall.  A conversation with hundreds of messages made opening a project, laying
out the panel and every rebuild slow, so only the newest messages are built.
Older ones stay in the conversation and are built on demand: a row at the top
offers them, and scrolling up to the top brings them in.
"""

from gi.repository import GLib, Gtk

CHAT_PAGE = 12
LOAD_CHUNK = 12
# Rows per history list.  Adding a row to a list moves the rows already in
# it, so small lists keep each addition cheap.
CHUNK_ROWS = 8
TOP_MARGIN_PX = 300


def window_start(host):
    """The index of the first message a rebuild builds."""
    total = len(host.ai_chat)
    keep = max(CHAT_PAGE, getattr(host, "_ai_chat_window", CHAT_PAGE))
    return max(0, total - keep)


def reset_window(host):
    """A different conversation starts with just the newest messages."""
    host._ai_chat_window = CHAT_PAGE


def add_message_row(host, message):
    """Build the row (or tool card) for one message of the conversation."""
    role = str(message.get("role") or "user")
    if role == "tool":
        host._add_ai_tool_message(message)
    else:
        host._add_ai_message(
            role,
            str(message.get("content") or ""),
            str(message.get("time") or ""),
            message=message,
        )


def build_window(host):
    """Build the newest messages and the row that offers the older ones."""
    start = window_start(host)
    host._ai_first_built = start
    host._ai_autoload_armed = False
    # A rebuild ends any loading of earlier messages that is still going on.
    host._ai_epoch = getattr(host, "_ai_epoch", 0) + 1
    host._ai_loading_earlier = False
    state = getattr(host, "_ai_prepend", None)
    if state is not None:
        state["pending"] = 0.0
    for message in host.ai_chat[start:]:
        add_message_row(host, message)
    host._ai_chat_window = len(host.ai_chat) - start
    sync_earlier_row(host)
    watch_scroll(host)


def hidden_count(host):
    return max(0, getattr(host, "_ai_first_built", 0))


def clear_history(host):
    """Remove every history list and forget the earlier-messages row."""
    history = getattr(host, "ai_history", None)
    earlier_list = getattr(host, "ai_earlier_list", None)
    if history is None:
        return
    child = history.get_first_child()
    while child is not None:
        following = child.get_next_sibling()
        if child is not earlier_list:
            history.remove(child)
        child = following
    if earlier_list is not None:
        while row := earlier_list.get_first_child():
            earlier_list.remove(row)
        earlier_list.set_visible(False)
    host.ai_earlier_row = None
    host._ai_chunk = None
    host._ai_chunk_rows = 0


def sync_earlier_row(host):
    """Show, update or remove the row that loads earlier messages."""
    earlier_list = host.ai_earlier_list
    row = getattr(host, "ai_earlier_row", None)
    hidden = hidden_count(host)
    if hidden <= 0:
        if row is not None and row.get_parent() is earlier_list:
            earlier_list.remove(row)
        host.ai_earlier_row = None
        earlier_list.set_visible(False)
        return
    if row is None or row.get_parent() is not earlier_list:
        row = Gtk.ListBoxRow()
        row.set_selectable(False)
        row.set_activatable(False)
        row.add_css_class("ai-row")
        button = Gtk.Button()
        button.add_css_class("flat")
        button.set_halign(Gtk.Align.CENTER)
        button.set_margin_top(6)
        button.set_margin_bottom(6)
        button.connect("clicked", lambda *_args: load_earlier(host))
        row.set_child(button)
        earlier_list.append(row)
        host.ai_earlier_row = row
    earlier_list.set_visible(True)
    count = min(LOAD_CHUNK, hidden)
    row.get_child().set_label(
        f"Show {count:,} earlier messages ({hidden:,} hidden)")


def _top_chunk(host):
    """The history list that the next older row goes into."""
    chunk = getattr(host, "_ai_chunk", None)
    if chunk is not None and host._ai_chunk_rows < CHUNK_ROWS:
        return chunk
    chunk = Gtk.ListBox()
    chunk.set_selection_mode(Gtk.SelectionMode.NONE)
    chunk.add_css_class("ai-chat-chunk")
    host.ai_history.insert_child_after(chunk, host.ai_earlier_list)
    host._ai_chunk = chunk
    host._ai_chunk_rows = 0
    return chunk


def load_earlier(host, count=LOAD_CHUNK, immediate=False):
    """Build the messages before the first built one, above it.

    A row costs several milliseconds to build and a few more to lay out, so
    unless ``immediate`` is set one row is added per frame, which keeps the
    window at full speed while the older messages fill in above the reader.
    """
    first = getattr(host, "_ai_first_built", 0)
    if first <= 0 or getattr(host, "_ai_loading_earlier", False):
        return 0
    target = max(0, first - count)
    if immediate:
        built = 0
        while host._ai_first_built > target:
            if not _insert_one(host):
                break
            built += 1
        sync_earlier_row(host)
        return built
    host._ai_loading_earlier = True
    epoch = getattr(host, "_ai_epoch", 0)

    def tick(_widget, _clock):
        if (getattr(host, "_ai_epoch", 0) != epoch
                or host._ai_first_built <= target):
            host._ai_loading_earlier = False
            sync_earlier_row(host)
            return GLib.SOURCE_REMOVE
        if not _insert_one(host):
            host._ai_loading_earlier = False
            return GLib.SOURCE_REMOVE
        sync_earlier_row(host)
        return GLib.SOURCE_CONTINUE

    host.ai_log.add_tick_callback(tick)
    return first - target


def _insert_one(host):
    """Build the message just before the first built one and put it on top."""
    index = host._ai_first_built - 1
    if index < 0:
        return False
    staged = []
    host._ai_staging = staged
    try:
        add_message_row(host, host.ai_chat[index])
    finally:
        host._ai_staging = None
    for row in staged:
        _top_chunk(host).insert(row, 0)
        host._ai_chunk_rows += 1
        _note_added_height(host, row)
    host._ai_first_built = index
    host._ai_chat_window = len(host.ai_chat) - index
    return True


def _note_added_height(host, row):
    """Remember how much taller the log is about to get above the reader."""
    state = getattr(host, "_ai_prepend", None)
    if state is None:
        return
    width = host.ai_log.get_width()
    if width <= 0:
        return
    height = row.measure(Gtk.Orientation.VERTICAL, width)[1]
    state["pending"] += height


def _on_height_changed(host, adjustment):
    """Keep the message being read still while rows appear above it.

    The log grows when the new rows are laid out.  The share of that growth
    that comes from the rows added above the reader moves the view down by
    the same amount, so the text does not jump.
    """
    state = host._ai_prepend
    upper = adjustment.get_upper()
    grown = upper - state["last_upper"]
    state["last_upper"] = upper
    if state["pending"] > 0 and grown > 0:
        shift = min(grown, state["pending"])
        state["pending"] -= shift
        adjustment.set_value(adjustment.get_value() + shift)


def watch_scroll(host):
    """Load earlier messages when the reader scrolls up to the top."""
    if getattr(host, "_ai_scroll_watched", False):
        return
    scrolled = getattr(host, "ai_log_scrolled", None)
    adjustment = scrolled.get_vadjustment() if scrolled else None
    if adjustment is None:
        return
    host._ai_scroll_watched = True
    host._ai_prepend = {"pending": 0.0, "last_upper": adjustment.get_upper()}
    adjustment.connect("value-changed", lambda adj: _on_scroll(host, adj))
    adjustment.connect("changed", lambda adj: _on_height_changed(host, adj))


def _on_scroll(host, adjustment):
    page = adjustment.get_page_size()
    if page <= 0:
        return
    value = adjustment.get_value()
    if value + page >= adjustment.get_upper() - 24:
        # Only a reader who has been at the bottom and then scrolls up counts;
        # the view starts at the top before it is moved to the newest message.
        host._ai_autoload_armed = True
        return
    if (host._ai_autoload_armed and value < TOP_MARGIN_PX
            and hidden_count(host) > 0
            and not getattr(host, "_ai_loading_earlier", False)):
        GLib.idle_add(_load_for_scroll, host)


def _load_for_scroll(host):
    load_earlier(host)
    return False
