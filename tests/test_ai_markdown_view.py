# -*- coding: utf-8 -*-
"""GTK structure tests for Markdown messages."""

import unittest

from tests.support import require_gtk


@require_gtk
class MarkdownViewTest(unittest.TestCase):
    def _view(self, text):
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from webstudio.ai.ui.markdown_view import MarkdownView

        view = MarkdownView()
        view.set_markdown(text)
        return Gtk, view

    @staticmethod
    def _children(widget):
        child = widget.get_first_child()
        while child is not None:
            yield child
            child = child.get_next_sibling()

    def test_text_blocks_share_one_label(self):
        Gtk, view = self._view("# Title\n\nOne paragraph.\n\nAnother.")
        first = view.get_first_child()
        self.assertIsInstance(first, Gtk.Label)
        self.assertIsNone(first.get_next_sibling())

    def test_table_becomes_a_grid_with_a_rule(self):
        Gtk, view = self._view(
            "Before.\n\n"
            "| Name | Lines | Size |\n"
            "| :--- | ---: | :---: |\n"
            "| main.py | 120 | 4.2 KB |")
        first = view.get_first_child()
        self.assertIsInstance(first, Gtk.Label)
        scrolled = first.get_next_sibling()
        self.assertIsInstance(scrolled, Gtk.ScrolledWindow)
        grid = scrolled.get_child().get_child()
        self.assertIsInstance(grid, Gtk.Grid)

        children = list(self._children(grid))
        labels = [child for child in children if isinstance(child, Gtk.Label)]
        rules = [child for child in children
                 if isinstance(child, Gtk.Separator)]
        self.assertEqual(len(labels), 6)
        self.assertEqual(len(rules), 1)

    def test_table_columns_follow_content_instead_of_a_fixed_width(self):
        Gtk, view = self._view(
            "| Name | Notes |\n"
            "| --- | --- |\n"
            "| A | A much longer note in this column |")
        scrolled = view.get_first_child()
        grid = scrolled.get_child().get_child()
        labels = [child for child in self._children(grid)
                  if isinstance(child, Gtk.Label)]
        # Header cells are the first two labels.
        self.assertGreater(
            labels[1].get_width_chars(), labels[0].get_width_chars())
        # The table follows the message width rather than a fixed 520px
        # column, while a zero minimum keeps it from widening the panel.
        self.assertEqual(scrolled.get_min_content_width(), 0)
        self.assertEqual(scrolled.get_max_content_width(), 780)
        self.assertTrue(scrolled.get_hexpand())
        self.assertEqual(scrolled.get_halign(), Gtk.Align.FILL)

    def test_table_headers_and_alignment_are_kept(self):
        Gtk, view = self._view(
            "| Name | Lines | Size |\n"
            "| :--- | ---: | :---: |\n"
            "| main.py | 120 | 4.2 KB |")
        grid = view.get_first_child().get_child().get_child()
        labels = [child for child in self._children(grid)
                  if isinstance(child, Gtk.Label)]
        headers = labels[:3]
        body = labels[3:]

        self.assertTrue(all("<b>" in label.get_label() for label in headers))
        self.assertEqual([label.get_xalign() for label in headers],
                         [0.0, 1.0, 0.5])
        self.assertEqual([label.get_xalign() for label in body],
                         [0.0, 1.0, 0.5])

    def test_markdown_view_can_replace_previous_content(self):
        Gtk, view = self._view("First.")
        view.set_markdown(
            "Second.\n\n"
            "| A | B |\n"
            "| --- | --- |\n"
            "| 1 | 2 |")
        self.assertIsInstance(view.get_first_child(), Gtk.Label)
        self.assertIsInstance(
            view.get_first_child().get_next_sibling(), Gtk.ScrolledWindow)

        view.set_markdown("Only text.")
        self.assertIsInstance(view.get_first_child(), Gtk.Label)
        self.assertIsNone(view.get_first_child().get_next_sibling())

    def test_markdown_view_can_clear_a_selection(self):
        Gtk, view = self._view("Some **text**.")
        self.assertIsInstance(view.get_first_child(), Gtk.Label)
        view.select_region(0, 0)


if __name__ == "__main__":
    unittest.main()
