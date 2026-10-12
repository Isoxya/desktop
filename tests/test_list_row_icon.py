# -*- coding: utf-8 -*-
"""List drags use a picture of the list row as the pointer image."""

import unittest

import gi

gi.require_version("Gdk", "4.0")
from gi.repository import Gdk

from webstudio.ui.list_row_icon import HEIGHT, WIDTH, row_icon


class ListRowIconTest(unittest.TestCase):
    def test_row_icon_is_a_paintable(self):
        icon = row_icon("Get Page Title", "Save: @page_title", False, "a1")
        self.assertIsInstance(icon, Gdk.Texture)
        self.assertEqual(icon.get_width(), WIDTH)
        self.assertEqual(icon.get_height(), HEIGHT)

    def test_row_icon_accepts_empty_values(self):
        self.assertIsNotNone(row_icon("", "", True))


if __name__ == "__main__":
    unittest.main()
