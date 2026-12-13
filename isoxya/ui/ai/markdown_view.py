# -*- coding: utf-8 -*-
"""Widgets for rendering Markdown messages in the AI transcript.

Plain blocks stay ``Gtk.Label`` widgets so they keep the light footprint and
selection behaviour of the rest of the chat.  Tables are real ``Gtk.Grid``
widgets: monospace text tables wrap into unreadable rows as soon as a column
is wider than the bubble.  A table that is still too wide scrolls sideways
inside the bubble instead of stretching the whole AI panel.
"""

from gi.repository import Gtk

from isoxya.app.logging import get_logger
from isoxya.ui.ai.markdown import (
    inline_markup,
    markdown_blocks,
    table_column_widths,
)

LOG = get_logger("ui.ai.markdown_view")


# The table fills the message bubble it belongs to.  This upper bound only
# stops a very wide table from asking for more natural width than the AI
# panel can ever provide; the scrolled window still shrinks with the panel.
_TABLE_MAX_WIDTH = 780


def _apply_markup(label, markup, fallback):
    """Set markup, keeping the chat usable if a renderer bug slips through."""
    try:
        label.set_markup(markup)
    except Exception as exc:
        LOG.warning("Could not render AI message markup: %s", exc)
        label.set_text(str(fallback or ""))


class MarkdownView(Gtk.Box):
    """A vertical stack of rendered Markdown blocks."""

    def __init__(self, link_handler=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._link_handler = link_handler
        self._labels = []
        # Set while an answer streams in: the blocks last shown and the widget
        # of each, so a new chunk only touches the blocks that changed.
        self._stream_blocks = None
        self._stream_widgets = []
        self.add_css_class("ai-text")

    def _clear(self):
        child = self.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            self.remove(child)
            child = next_child
        self._labels = []

    def stream_markdown(self, text):
        """Show a growing answer, rebuilding only what the new text changed.

        ``set_markdown`` throws every block away and lays all of them out
        again, which makes a long streaming answer slower with every chunk.
        Here each block keeps its own widget, so a chunk that only extends
        the last paragraph updates that one label.  Blocks are not merged
        into one label while streaming; ``set_markdown`` merges them again.
        """
        blocks = list(markdown_blocks(text))
        previous = self._stream_blocks
        if previous is None:
            self._clear()
            self._stream_widgets = []
            previous = []
        same = 0
        limit = min(len(previous), len(blocks))
        while same < limit and previous[same] == blocks[same]:
            same += 1
        # Blocks after the first difference: reuse a label in place when both
        # old and new are text, otherwise drop the widget and build it again.
        index = same
        while index < len(blocks):
            kind, block = blocks[index]
            if index < len(previous):
                old_kind = previous[index][0]
                widget = self._stream_widgets[index]
                if kind == "markup" and old_kind == "markup":
                    _apply_markup(widget, block, block)
                    index += 1
                    continue
                self._drop_stream_widgets(index)
                previous = previous[:index]
            self._stream_widgets.append(self._stream_widget(kind, block))
            index += 1
        if len(previous) > len(blocks):
            self._drop_stream_widgets(len(blocks))
        self._stream_blocks = blocks

    def _stream_widget(self, kind, block):
        widget = (self._build_table(block) if kind == "table"
                  else self._build_label(block))
        self.append(widget)
        return widget

    def _drop_stream_widgets(self, start):
        for widget in self._stream_widgets[start:]:
            self.remove(widget)
            if widget in self._labels:
                self._labels.remove(widget)
        del self._stream_widgets[start:]

    def set_markdown(self, text):
        """Replace the current blocks with the Markdown in ``text``."""
        self._clear()
        self._stream_blocks = None
        self._stream_widgets = []

        # Keep consecutive text blocks in one label.  Apart from using fewer
        # widgets, this keeps selection working across paragraph, heading and
        # code boundaries in the common case where a message has no table.
        pending_markup = []

        def flush_markup():
            if pending_markup:
                self.append(self._build_label("\n\n".join(pending_markup)))
                pending_markup.clear()

        for kind, block in markdown_blocks(text):
            if kind == "table":
                flush_markup()
                self.append(self._build_table(block))
            else:
                pending_markup.append(block)
        flush_markup()

    def select_region(self, start, end):
        """Clear a selection left on a block that went back to display."""
        for label in self._labels:
            label.select_region(start, end)

    def _build_label(self, markup):
        label = Gtk.Label()
        _apply_markup(label, markup, markup)
        label.set_wrap(True)
        # WORD, not WORD_CHAR: WORD_CHAR reports the full line as its minimum
        # width, which lets a long code block widen the AI panel.
        label.set_wrap_mode(Gtk.WrapMode.WORD)
        label.set_max_width_chars(56)
        label.set_selectable(True)
        label.set_xalign(0.0)
        label.set_yalign(0.0)
        label.add_css_class("ai-text")
        if self._link_handler is not None:
            label.connect("activate-link", self._link_handler)
        self._labels.append(label)
        return label

    def _build_table(self, table):
        grid = Gtk.Grid()
        grid.set_column_spacing(10)
        grid.set_row_spacing(4)
        grid.set_hexpand(True)
        grid.set_halign(Gtk.Align.FILL)
        grid.add_css_class("ai-table")
        widths = table_column_widths(table)

        for column, cell in enumerate(table["header"]):
            grid.attach(
                self._cell(
                    cell, table["alignments"][column], widths[column],
                    header=True),
                column, 0, 1, 1)

        rule = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        rule.add_css_class("ai-table-rule")
        rule.set_margin_top(1)
        rule.set_margin_bottom(1)
        grid.attach(rule, 0, 1, len(table["header"]), 1)

        for row_number, row in enumerate(table["rows"], start=2):
            for column, cell in enumerate(row):
                grid.attach(
                    self._cell(
                        cell, table["alignments"][column], widths[column]),
                    column, row_number, 1, 1)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(grid)
        scrolled.set_policy(
            Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        # The grid gets whatever width the message bubble has, so even a table
        # with a single short column lines up with the prose above it instead
        # of shrinking to its content.  A wider table scrolls sideways inside
        # this window; the zero minimum width keeps the table from forcing the
        # whole AI panel wider.
        scrolled.set_propagate_natural_width(True)
        scrolled.set_propagate_natural_height(True)
        scrolled.set_min_content_width(0)
        scrolled.set_max_content_width(_TABLE_MAX_WIDTH)
        scrolled.set_hexpand(True)
        scrolled.set_halign(Gtk.Align.FILL)
        scrolled.add_css_class("ai-table-scroll")
        return scrolled

    def _cell(self, text, alignment, width_chars, header=False):
        markup = inline_markup(text)
        if header:
            markup = "<b>%s</b>" % markup
        label = Gtk.Label()
        _apply_markup(label, markup, text)
        label.set_wrap(True)
        label.set_wrap_mode(Gtk.WrapMode.WORD)
        # width-chars is also the width the cell measures its wrapped height
        # at.  With only max-width-chars, the minimum height is calculated at
        # one character per line and a short note can reserve hundreds of
        # pixels of empty space below the table.
        label.set_width_chars(width_chars)
        label.set_max_width_chars(width_chars)
        label.set_selectable(True)
        label.set_hexpand(True)
        label.set_halign(Gtk.Align.FILL)
        label.set_valign(Gtk.Align.START)
        label.set_xalign({
            "center": 0.5,
            "right": 1.0,
        }.get(alignment, 0.0))
        label.add_css_class("ai-table-cell")
        if header:
            label.add_css_class("ai-table-header")
        if self._link_handler is not None:
            label.connect("activate-link", self._link_handler)
        self._labels.append(label)
        return label
