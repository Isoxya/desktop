# -*- coding: utf-8 -*-
"""A list row drawn as the image that follows the pointer during a drag."""

import cairo
import gi

gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib

from webstudio.ui.graph.painter import DARK, LIGHT

HEIGHT = 56
WIDTH = 260


def row_icon(title, subtitle="", dark=False, chip=""):
    """Return a paintable that looks like a row in the action/variable list."""
    theme = DARK if dark else LIGHT
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, WIDTH, HEIGHT)
    cr = cairo.Context(surface)
    _rounded(cr, 1, 1, WIDTH - 2, HEIGHT - 2, 8)
    cr.set_source_rgba(*theme.card_fill)
    cr.fill_preserve()
    cr.set_source_rgba(*theme.card_line)
    cr.set_line_width(1.0)
    cr.stroke()

    # Drag-handle dots, as in the list rows.
    cr.set_source_rgba(*theme.dim)
    for y in (HEIGHT / 2 - 6, HEIGHT / 2, HEIGHT / 2 + 6):
        cr.new_sub_path()
        cr.arc(16, y, 1.8, 0, 2 * 3.14159)
        cr.fill()

    x = 32
    _text(cr, str(title or ""), x, 8, 13, theme.text, bold=True)
    if subtitle:
        _text(cr, str(subtitle)[:70], x, 30, 11, theme.dim)
    if chip:
        label = str(chip)
        width = 12 + len(label) * 6
        _rounded(cr, WIDTH - width - 12, 8, width, 18, 6)
        cr.set_source_rgba(*theme.chip)
        cr.fill()
        _text(cr, label, WIDTH - width - 6, 11, 10, theme.dim)

    data = GLib.Bytes.new(surface.get_data())
    return Gdk.MemoryTexture.new(
        WIDTH, HEIGHT, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
        data, surface.get_stride())


def _rounded(cr, x, y, width, height, radius):
    cr.new_sub_path()
    cr.arc(x + radius, y + radius, radius, 3.14159, 1.5 * 3.14159)
    cr.arc(x + width - radius, y + radius, radius, 1.5 * 3.14159, 0)
    cr.arc(x + width - radius, y + height - radius, radius, 0, 0.5 * 3.14159)
    cr.arc(x + radius, y + height - radius, radius, 0.5 * 3.14159, 3.14159)
    cr.close_path()


def _text(cr, text, x, y, size, colour, bold=False):
    cr.select_font_face("Sans", 0, 1 if bold else 0)
    cr.set_font_size(size)
    cr.set_source_rgba(*colour)
    cr.move_to(x, y + size)
    cr.show_text(text)
