# -*- coding: utf-8 -*-
"""Markdown rendering for AI chat messages."""

import unittest
from unittest.mock import patch

from tests.support import REPO_ROOT, require_gtk
from webstudio.ai.ui.markdown import (
    markdown_blocks,
    set_label_markup,
    table_column_widths,
    to_pango_markup,
)


class AIMarkdownTest(unittest.TestCase):
    def test_plain_text_is_escaped_for_pango(self):
        rendered = to_pango_markup("a < b & c > d")
        self.assertEqual(rendered, "a &lt; b &amp; c &gt; d")

    def test_inline_markdown_is_rendered(self):
        rendered = to_pango_markup(
            "**bold** and *italic* and `x < y` and ~~gone~~")
        self.assertIn("<b>bold</b>", rendered)
        self.assertIn("<i>italic</i>", rendered)
        self.assertIn(
            '<span font_family="monospace">x &lt; y</span>', rendered)
        self.assertIn("<s>gone</s>", rendered)

    def test_triple_emphasis_is_bold_and_italic(self):
        self.assertIn("<b><i>both</i></b>", to_pango_markup("***both***"))

    def test_headings_and_paragraphs_are_separate_blocks(self):
        rendered = to_pango_markup("# Title\n\nA paragraph.")
        self.assertIn('size="x-large"', rendered)
        self.assertIn("Title", rendered)
        self.assertIn("\n\nA paragraph.", rendered)

    def test_setext_headings_are_rendered(self):
        rendered = to_pango_markup("Title\n=====\n\nSubtitle\n---")
        self.assertIn('size="x-large"', rendered)
        self.assertIn('size="large"', rendered)
        self.assertIn("Title", rendered)
        self.assertIn("Subtitle", rendered)

    def test_fenced_code_is_monospace_and_escaped(self):
        rendered = to_pango_markup(
            "```python\nprint('<tag>')\n```")
        self.assertIn('<span font_family="monospace">', rendered)
        self.assertIn("print('&lt;tag&gt;')", rendered)
        self.assertNotIn("<tag>", rendered)

    def test_unclosed_code_fence_keeps_the_rest_as_code(self):
        rendered = to_pango_markup("```\nstill code")
        self.assertIn("still code", rendered)
        self.assertIn('<span font_family="monospace">', rendered)

    def test_lists_keep_their_markers_and_indentation(self):
        rendered = to_pango_markup(
            "- one\n- two\n  - nested\n\n1. first\n2. second")
        self.assertIn("• one", rendered)
        self.assertIn("  • nested", rendered)
        self.assertIn("1. first", rendered)
        self.assertIn("2. second", rendered)

    def test_task_list_items_get_checkboxes(self):
        rendered = to_pango_markup("- [x] done\n- [ ] todo")
        self.assertIn("☑ done", rendered)
        self.assertIn("☐ todo", rendered)

    def test_blockquotes_and_rules_are_marked(self):
        rendered = to_pango_markup("> quoted\n\n---")
        self.assertIn("│", rendered)
        self.assertIn("quoted", rendered)
        self.assertIn("────", rendered)

    def test_safe_links_become_anchors(self):
        rendered = to_pango_markup(
            "[docs](https://example.com/a?x=1&y=2) and <https://example.org>")
        self.assertIn(
            '<a href="https://example.com/a?x=1&amp;y=2">docs</a>', rendered)
        self.assertIn(
            '<a href="https://example.org">https://example.org</a>', rendered)

    def test_bare_urls_are_not_nested_inside_another_anchor(self):
        rendered = to_pango_markup("See https://example.com/docs.")
        self.assertEqual(rendered.count("<a "), 1)
        self.assertIn(
            '<a href="https://example.com/docs">https://example.com/docs</a>.',
            rendered)

    def test_bare_www_links_get_an_https_scheme(self):
        rendered = to_pango_markup("See www.example.com for details.")
        self.assertIn(
            '<a href="https://www.example.com">www.example.com</a>', rendered)

    def test_unsafe_links_stay_visible_text(self):
        rendered = to_pango_markup("[click](javascript:alert(1))")
        self.assertNotIn("<a ", rendered)
        self.assertIn("click", rendered)
        self.assertIn("javascript:alert(1)", rendered)

    def test_pipe_tables_are_aligned_in_monospace(self):
        rendered = to_pango_markup(
            "| Name | Value |\n| --- | --- |\n| a | **b** |")
        self.assertIn('<span font_family="monospace">', rendered)
        self.assertIn("<b>Name</b> | <b>Value</b>", rendered)
        self.assertIn("---- | -----", rendered)
        self.assertIn("<b>b</b>", rendered)

    def test_pipes_inside_code_spans_do_not_split_table_cells(self):
        rendered = to_pango_markup(
            "| A | B |\n| --- | --- |\n| `x|y` | z |")
        self.assertIn('font_family="monospace">x|y</span>', rendered)
        self.assertIn("| z", rendered)

    def test_table_alignment_markers_are_kept(self):
        blocks = list(markdown_blocks(
            "| Name | Lines | Size |\n"
            "| :--- | ---: | :---: |\n"
            "| main.py | 120 | 4.2 KB |"))
        self.assertEqual(blocks[0][0], "table")
        table = blocks[0][1]
        self.assertEqual(table["alignments"], ["left", "right", "center"])
        self.assertEqual(table["header"], ["Name", "Lines", "Size"])
        self.assertEqual(table["rows"], [["main.py", "120", "4.2 KB"]])

    def test_table_markup_right_aligns_numbers(self):
        rendered = to_pango_markup(
            "| File | Lines |\n| --- | ---: |\n| main.py | 120 |")
        self.assertIn("main.py |   120", rendered)

    def test_table_column_widths_follow_content(self):
        table = {
            "header": ["Name", "Notes"],
            "alignments": ["left", "left"],
            "rows": [["A", "A much longer note in this column"]],
        }
        widths = table_column_widths(table)
        self.assertGreater(widths[1], widths[0])
        self.assertLessEqual(max(widths), 32)

    def test_table_column_widths_keep_many_columns_narrow(self):
        table = {
            "header": ["A"] * 10,
            "alignments": ["left"] * 10,
            "rows": [["1"] * 10],
        }
        widths = table_column_widths(table)
        self.assertEqual(len(widths), 10)
        self.assertTrue(all(width == 6 for width in widths))

    def test_tables_are_separate_blocks(self):
        blocks = list(markdown_blocks(
            "Before.\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\nAfter."))
        self.assertEqual([kind for kind, _ in blocks],
                         ["markup", "table", "markup"])

    def test_underscores_inside_identifiers_stay_literal(self):
        rendered = to_pango_markup("foo_bar_baz and foo__bar__baz")
        self.assertNotIn("<i>", rendered)
        self.assertNotIn("<b>", rendered)

    def test_label_helpers_sets_markup(self):
        class Label:
            def __init__(self):
                self.markup = None
                self.text = None

            def set_markup(self, value):
                self.markup = value

            def set_text(self, value):
                self.text = value

        label = Label()
        set_label_markup(label, "**bold**")
        self.assertEqual(label.markup, "<b>bold</b>")
        self.assertIsNone(label.text)

    def test_label_helper_falls_back_to_plain_text(self):
        class Label:
            def __init__(self):
                self.text = None

            def set_markup(self, _value):
                raise ValueError("bad markup")

            def set_text(self, value):
                self.text = value

        label = Label()
        with patch("builtins.print"):
            set_label_markup(label, "**bold**")
        self.assertEqual(label.text, "**bold**")

    def test_chat_views_use_the_markdown_renderer(self):
        for name in ("chat_view.py", "editing.py", "resume.py"):
            path = REPO_ROOT / "webstudio" / "ai" / "ui" / name
            self.assertIn(
                "set_markdown",
                path.read_text(encoding="utf-8"),
                f"{name} bypasses Markdown rendering")

    def test_markdown_tables_use_bounded_widgets(self):
        source = (
            REPO_ROOT / "webstudio" / "ai" / "ui" / "markdown_view.py"
        ).read_text(encoding="utf-8")
        self.assertIn("Gtk.Grid()", source)
        self.assertIn("Gtk.ScrolledWindow()", source)
        # width-chars keeps a wrapped cell from measuring its height at one
        # character per line.
        self.assertIn("set_width_chars", source)
        # The old fixed 520px table width made tables narrower than the
        # answers above them.  The scroll window now follows the bubble.
        self.assertIn("set_min_content_width(0)", source)
        self.assertNotIn("_TABLE_WIDTH", source)

    def test_model_messages_use_one_width_for_text_and_tables(self):
        chat_source = (
            REPO_ROOT / "webstudio" / "ai" / "ui" / "chat_view.py"
        ).read_text(encoding="utf-8")
        self.assertIn(
            "text.set_halign(Gtk.Align.START if mine else Gtk.Align.FILL)",
            chat_source)
        self.assertIn(
            "bubble.set_halign(Gtk.Align.END if mine else Gtk.Align.FILL)",
            chat_source)
        self.assertIn("bubble.set_hexpand(not mine)", chat_source)

    def test_chat_labels_use_word_wrap(self):
        # Pango's WORD_CHAR mode reports the full unwrapped line as its
        # minimum width, so one long code block can widen the whole panel.
        source = (
            REPO_ROOT / "webstudio" / "ai" / "ui" / "markdown_view.py"
        ).read_text(encoding="utf-8")
        self.assertIn("Gtk.WrapMode.WORD)", source)
        self.assertNotIn("Gtk.WrapMode.WORD_CHAR", source)


if __name__ == "__main__":
    unittest.main()


@require_gtk
class StreamingMarkdownTest(unittest.TestCase):
    def _text(self, view):
        parts = []
        child = view.get_first_child()
        while child is not None:
            if hasattr(child, "get_text"):
                parts.append(child.get_text())
            child = child.get_next_sibling()
        return "\n".join(parts)

    def test_a_streamed_answer_ends_up_like_a_full_render(self):
        from webstudio.ai.ui.markdown_view import MarkdownView

        full = ("# Title\n\nFirst **paragraph** with `code`.\n\n"
                "- one\n- two\n\n```\ncode block\n```\n\nLast words here.")
        streamed = MarkdownView()
        for end in range(1, len(full) + 1, 7):
            streamed.stream_markdown(full[:end])
        streamed.stream_markdown(full)
        reference = MarkdownView()
        reference.set_markdown(full)
        self.assertEqual(self._text(streamed).replace("\n", ""),
                         self._text(reference).replace("\n", ""))

    def test_a_chunk_only_touches_the_last_block(self):
        from webstudio.ai.ui.markdown_view import MarkdownView

        view = MarkdownView()
        view.stream_markdown("First paragraph.\n\nSecond")
        first = view.get_first_child()
        second = first.get_next_sibling()
        view.stream_markdown("First paragraph.\n\nSecond paragraph grows")
        self.assertIs(view.get_first_child(), first)
        self.assertIs(first.get_next_sibling(), second)
        self.assertEqual(second.get_text(), "Second paragraph grows")
        view.stream_markdown("First paragraph.\n\nSecond paragraph grows\n\nThird")
        self.assertIs(view.get_first_child(), first)
        self.assertIs(first.get_next_sibling(), second)
        self.assertEqual(second.get_next_sibling().get_text(), "Third")

    def test_a_shorter_text_removes_blocks_and_set_markdown_resets(self):
        from webstudio.ai.ui.markdown_view import MarkdownView

        view = MarkdownView()
        view.stream_markdown("One\n\nTwo\n\nThree")
        view.stream_markdown("One")
        count = 0
        child = view.get_first_child()
        while child is not None:
            count += 1
            child = child.get_next_sibling()
        self.assertEqual(count, 1)
        view.set_markdown("A\n\nB")
        self.assertIsNone(view._stream_blocks)
        self.assertEqual(self._text(view).replace("\n", ""), "AB")
