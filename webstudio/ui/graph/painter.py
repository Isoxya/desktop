# -*- coding: utf-8 -*-
"""Drawing a laid-out level with Cairo and Pango.

The painter knows nothing about windows or input: it is given a Cairo
context, the level and its layout, which part of it is in view and which
card is selected, and it paints.  Only what is in view is drawn, and small
text is skipped when the picture is zoomed far out, so a large project stays
smooth.  What changes while the pointer moves (hover, the running action,
a wire being dragged) is drawn on top by :meth:`Painter.paint_overlay`, so
the picture underneath can be kept.
"""

import colorsys
import math
import zlib
from dataclasses import dataclass

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")

from gi.repository import Pango, PangoCairo

from webstudio.graph import ports as kinds
from webstudio.graph.level import BOUNDARY_KINDS
from webstudio.ui.graph.motion_paint import MotionPainter
from webstudio.graph.layout import (
    FLOW_IN, INDENT, MENU_GAP, MENU_H, MENU_W, OPEN_W, ROW_H, SUBTITLE_H,
    TITLE_H, V_GAP, header_height, menu_rect, open_rect, pin_anchor_key,
    pin_offset, row_height,
)

# Below this zoom the ports and their names are left out, and below the
# second one only the card titles remain.
DETAIL_ZOOM = 0.5
# How far apart (in graph units) the ends of a data wire are before it is
# drawn faintly.
FAR_WIRE = 90
# Execution-order and variable wires share one line style: the same weight
# and the same curve.
WIRE_WIDTH = 2.2
# Keep the same bend the layout uses for wire hit testing, and small enough
# that a wire does not loop far outside the cards at the edge of the canvas.
WIRE_CURVE = 240
# Execution-order wires use the original short bend; value wires are allowed
# a wider curve so a transient circle can sit between their ends.
FLOW_CURVE = 120
# The background grid: a line every GRID_STEP units and a stronger one every
# GRID_MAJOR lines.  Zoomed out the fine lines go, then all of them.
GRID_STEP = 24
GRID_MAJOR = 5
GRID_FINE_ZOOM = 0.6
GRID_ZOOM = 0.2
TITLE_ZOOM = 0.22


@dataclass(frozen=True)
class Theme:
    background: tuple
    card_fill: tuple
    card_line: tuple
    header_line: tuple
    text: tuple
    dim: tuple
    flow: tuple
    accent: tuple
    warning: tuple
    error: tuple
    chip: tuple
    grid: tuple
    saturation: float
    lightness: float


DARK = Theme(
    background=(0.14, 0.14, 0.15, 1.0),
    card_fill=(0.21, 0.21, 0.22, 1.0),
    card_line=(1, 1, 1, 0.16),
    header_line=(1, 1, 1, 0.10),
    text=(0.96, 0.96, 0.97, 1.0),
    dim=(0.96, 0.96, 0.97, 0.58),
    flow=(0.78, 0.78, 0.82, 0.85),
    accent=(0.21, 0.52, 0.89, 1.0),
    warning=(0.96, 0.62, 0.10, 1.0),
    error=(0.90, 0.33, 0.35, 1.0),
    chip=(1, 1, 1, 0.10),
    grid=(1, 1, 1, 0.05),
    saturation=0.55, lightness=0.64)

LIGHT = Theme(
    background=(0.96, 0.96, 0.96, 1.0),
    card_fill=(1.0, 1.0, 1.0, 1.0),
    card_line=(0, 0, 0, 0.20),
    header_line=(0, 0, 0, 0.10),
    text=(0.12, 0.12, 0.13, 1.0),
    dim=(0.12, 0.12, 0.13, 0.58),
    flow=(0.30, 0.30, 0.34, 0.85),
    accent=(0.21, 0.52, 0.89, 1.0),
    warning=(0.80, 0.45, 0.0, 1.0),
    error=(0.75, 0.16, 0.18, 1.0),
    chip=(0, 0, 0, 0.07),
    grid=(0, 0, 0, 0.07),
    saturation=0.60, lightness=0.42)


def variable_color(name, theme):
    """A stable colour for a variable name, so its wires are easy to follow."""
    hue = (zlib.crc32(str(name).encode("utf-8")) % 360) / 360.0
    red, green, blue = colorsys.hls_to_rgb(
        hue, theme.lightness, theme.saturation)
    return (red, green, blue, 1.0)


# What the little mark before a variable's name says about its kind.
GLYPHS = {
    kinds.DICT: "{ }", kinds.LIST: "[ ]", kinds.TEXT: "Aa",
    kinds.NUMBER: "#", kinds.BOOL: "✓", kinds.FILE: "▤", kinds.ANY: "",
}
KIND_WORDS = {
    kinds.DICT: "dictionary", kinds.LIST: "list", kinds.TEXT: "text",
    kinds.NUMBER: "number", kinds.BOOL: "true or false", kinds.FILE: "file",
    kinds.ANY: "value",
}
_CONTAINERS = (kinds.DICT, kinds.LIST)


class TextCache:
    """Pango layouts, kept so text is shaped once and only drawn afterwards."""

    def __init__(self, font_family="Sans"):
        self.family = font_family
        self._layouts = {}

    def layout(self, cr, text, size, bold=False, width=None, italic=False):
        if width is not None and not math.isfinite(width):
            width = 1000
        key = (text, size, bold, italic, None if width is None else max(1, int(width)))
        layout = self._layouts.get(key)
        if layout is None:
            if len(self._layouts) > 6000:
                self._layouts.clear()
            layout = PangoCairo.create_layout(cr)
            description = Pango.FontDescription(self.family)
            description.set_absolute_size(size * Pango.SCALE)
            if bold:
                description.set_weight(Pango.Weight.BOLD)
            if italic:
                description.set_style(Pango.Style.ITALIC)
            layout.set_font_description(description)
            layout.set_text(text, -1)
            if width is not None:
                layout.set_width(int(max(width, 1) * Pango.SCALE))
                layout.set_ellipsize(Pango.EllipsizeMode.END)
            self._layouts[key] = layout
        return layout


def rounded(cr, x, y, w, h, radius):
    radius = min(radius, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - radius, y + radius, radius, -math.pi / 2, 0)
    cr.arc(x + w - radius, y + h - radius, radius, 0, math.pi / 2)
    cr.arc(x + radius, y + h - radius, radius, math.pi / 2, math.pi)
    cr.arc(x + radius, y + radius, radius, math.pi, 1.5 * math.pi)
    cr.close_path()


def _rgba(cr, color, alpha=1.0):
    cr.set_source_rgba(color[0], color[1], color[2], color[3] * alpha)


@dataclass
class PaintState:
    selected: str = ""
    # Cards picked together; the one in ``selected`` is among them.
    selection: frozenset = frozenset()
    zoom: float = 1.0


@dataclass
class Overlay:
    """What is going on right now, drawn above the cached picture."""

    hover: object = None            # a layout.Hit
    running: str = ""
    # A wire being dragged: (start point, end point, colour key, target Hit).
    wire: object = None
    moving: str = ""
    # More than one card can be dragged together.  ``moving`` stays for the
    # single-card path used by older callers.
    moving_cards: tuple = ()
    # A transient circle can be dragged by itself.
    moving_token: str = ""
    moving_token_offset: tuple = (0.0, 0.0)
    # Transient offset while cards are dragged; the layout itself is not
    # touched, so every wire and token still comes from the scene.
    moving_offset: tuple = (0.0, 0.0)
    # A rubber-band rectangle in graph units: (x1, y1, x2, y2).
    marquee: object = None


def _skipped(card_id, skip):
    """Whether a card is left to the live overlay rather than the backdrop."""
    if not skip:
        return False
    if isinstance(skip, str):
        return card_id == skip
    return card_id in skip


def _wanted(edge, skip, only):
    """Whether a wire is drawn: not one of ``skip``'s, or only ``only``'s."""
    if _skipped(edge.src, skip) or _skipped(edge.dst, skip):
        return False
    return not only or only in (edge.src, edge.dst)


def _root_skipped(level, skip, root):
    """Whether the live overlay is redrawing every wire for a transient."""
    if not skip:
        return False
    return any(token.root == root and _skipped(token.id, skip)
               for token in getattr(level, "tokens", ()))


class Painter(MotionPainter):
    def __init__(self, theme=DARK, font_family="Sans"):
        self.theme = theme
        self.text = TextCache(font_family)

    @staticmethod
    def _show(cr, layout):
        PangoCairo.update_layout(cr, layout)
        PangoCairo.show_layout(cr, layout)

    # -- the whole picture ------------------------------------------------- #
    def paint(self, cr, level, layout, view, state, focus=None, skip=""):
        """Paint what is inside ``view`` (a :class:`Box` in graph units).

        ``focus`` is the set of cards left at full strength while one is
        selected (see :meth:`focus_for`).  ``skip`` is a card left out, for
        the one being dragged.
        """
        _rgba(cr, self.theme.background)
        cr.paint()
        self._grid(cr, view, state.zoom)
        # Wires are long and mostly straight; a coarser curve is as good to
        # the eye and strokes several times faster.
        cr.set_tolerance(0.8)
        self._flow_edges(cr, level, layout, view, focus, skip)
        self._data_edges(cr, level, layout, view, state, skip)
        self._tokens(cr, level, layout, view, skip)
        self._cards(cr, level, layout, view, state, focus, skip)

    def _token_circle(self, cr, point, root):
        _rgba(cr, variable_color(root, self.theme), 1.0)
        cr.new_sub_path()
        cr.arc(point[0], point[1], 7, 0, 2 * math.pi)
        cr.fill()
        _rgba(cr, self.theme.text, 1.0)
        cr.set_line_width(1.4)
        cr.stroke()

    def _tokens(self, cr, level, layout, view, skip=""):
        """Small circles naming the transient values.

        A circle has its own place in a variable column.  During a drag the
        backdrop is painted with ``skip`` set, and the live overlay draws only
        the item that is actually moving.
        """
        for token in getattr(level, "tokens", ()):
            if _skipped(token.id, skip):
                continue
            point = self._token_point(level, layout, token.id)
            if point is None or not all(math.isfinite(value)
                                        for value in point):
                continue
            if not view.contains(point[0], point[1], slack=16):
                continue
            self._token_circle(cr, point, token.root)

    def _token_point(self, level, layout, token_id):
        point = layout.tokens.get(token_id)
        if point is not None:
            return point
        token = next((item for item in getattr(level, "tokens", ())
                      if item.id == token_id), None)
        if token is None:
            return None
        start = layout.anchor(token.src, token.src_key)
        end = layout.anchor(token.dst, token.dst_key)
        if start is None or end is None:
            return None
        return ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)

    def _wire_highlight(self, cr, layout, view, edge):
        """Show the wire under the pointer clearly enough to click it."""
        points = layout.data_wire(edge)
        if points is None or not self._wire_visible(points, view):
            return
        _rgba(cr, self.theme.accent, 1.0)
        cr.set_line_width(5.0)
        cr.set_dash([5, 4] if edge.carried else [])
        self._wire_path(cr, points)
        cr.stroke()
        cr.set_dash([])

    def _cards(self, cr, level, layout, view, state, focus, skip):
        for card_id in layout.order:
            box = layout.boxes.get(card_id)
            if box is None or _skipped(card_id, skip) \
                    or not box.intersects(view):
                continue
            card = level.cards.get(card_id)
            if card is not None:
                self._card(cr, level, card, box, layout, state, focus)

    def _grid(self, cr, view, zoom):
        """Lines in the background, in graph units, so the picture has a
        sense of place and cards can be lined up by eye."""
        if zoom < GRID_ZOOM:
            return
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        cr.set_line_width(1.0 / zoom)
        columns = range(math.floor(view.x / GRID_STEP),
                        math.ceil(view.right / GRID_STEP) + 1)
        rows = range(math.floor(view.y / GRID_STEP),
                     math.ceil(view.bottom / GRID_STEP) + 1)
        for major in (False, True):
            if not major and zoom < GRID_FINE_ZOOM:
                continue
            _rgba(cr, self.theme.grid, 1.8 if major else 1.0)
            for index in columns:
                if (index % GRID_MAJOR == 0) == major:
                    cr.move_to(index * GRID_STEP, view.y)
                    cr.line_to(index * GRID_STEP, view.bottom)
            for index in rows:
                if (index % GRID_MAJOR == 0) == major:
                    cr.move_to(view.x, index * GRID_STEP)
                    cr.line_to(view.right, index * GRID_STEP)
            cr.stroke()
        cr.set_antialias(cairo.ANTIALIAS_DEFAULT)

    @staticmethod
    def focus_for(level, chosen):
        """The cards that stay fully visible while ``chosen`` is selected."""
        if not chosen or chosen not in level.cards:
            return None
        focus = {chosen}
        selected_card = level.cards.get(chosen)
        if selected_card is not None and getattr(
                selected_card, "variable", ""):
            focus.update(
                card.id for card in level.cards.values()
                if getattr(card, "variable", "") == selected_card.variable)
        for edge in level.data_edges:
            if edge.src == chosen or edge.dst == chosen:
                focus.update((edge.src, edge.dst))
        for edge in level.flow_edges:
            if edge.src == chosen or edge.dst == chosen:
                focus.update((edge.src, edge.dst))
        return focus

    # -- cards ---------------------------------------------------------------- #
    def _card(self, cr, level, card, box, layout, state, focus):
        theme = self.theme
        dimmed = focus is not None and card.id not in focus
        alpha = 0.35 if dimmed else 1.0
        zoom = state.zoom
        if card.kind in ("start", "end"):
            self._start(cr, card, box, layout, state, alpha, zoom)
            return
        rounded(cr, box.x, box.y, box.w, box.h, 8)
        _rgba(cr, theme.card_fill, alpha)
        cr.fill_preserve()
        outline, width = theme.card_line, 1.0
        if card.id == state.selected or card.id in state.selection:
            outline, width = theme.accent, 2.0
        _rgba(cr, outline, alpha if width == 1.0 else 1.0)
        cr.set_line_width(width)
        cr.stroke()
        if zoom < TITLE_ZOOM:
            return

        padding = 10
        variable = card.kind == "variable"
        reserve = MENU_W + 14
        if card.openable:
            reserve += OPEN_W + MENU_GAP + 4
        title = self.text.layout(
            cr, card.title, 13, bold=card.kind != "note",
            width=max(20, box.w - 2 * padding - reserve),
            italic=card.kind == "note")
        _rgba(cr, theme.text if card.kind != "note" else theme.dim, alpha)
        title_x = box.x + padding
        if card.flows:
            title_x += 6
        cr.move_to(title_x, box.y + 6)
        self._show(cr, title)
        if card.flows:
            self._flow_pin(cr, layout.anchor(card.id, FLOW_IN), alpha)
        if card.pins and card.kind != "branch":
            self._flow_pin(cr, layout.anchor(
                card.id, pin_anchor_key(card.pins[0].key)), alpha)
        if card.openable and zoom >= DETAIL_ZOOM * 0.6:
            self._open_button(cr, box, alpha)
        if zoom >= DETAIL_ZOOM * 0.6:
            if card.kind == "variable":
                # A variable card gets a trash button instead of a menu, and
                # only while nothing is wired to this instance.
                if not level.card_connected(card.id):
                    self._trash_button(cr, box, alpha)
            elif card.kind not in ("start", "end"):
                self._menu_button(cr, box, alpha)
        if zoom < DETAIL_ZOOM:
            return

        top = box.y + TITLE_H
        if card.subtitle:
            subtitle = self.text.layout(
                cr, card.subtitle, 11, width=box.w - 2 * padding)
            _rgba(cr, theme.dim, alpha)
            cr.move_to(box.x + padding, box.y + TITLE_H - 6)
            self._show(cr, subtitle)
            top += SUBTITLE_H
        if card.kind == "branch":
            self._branches(cr, card, box, layout, alpha)
            top += len(card.pins) * ROW_H
        rows = layout.rows.get(card.id, ())
        if rows:
            cr.move_to(box.x + 6, top - 2)
            cr.line_to(box.right - 6, top - 2)
            _rgba(cr, theme.header_line, alpha)
            cr.set_line_width(1.0)
            cr.stroke()
        row_top = top
        for row in rows:
            height = row_height(row)
            center = row_top + height / 2
            if row.more:
                label = self.text.layout(cr, "More", 11, italic=True)
                _rgba(cr, theme.dim, alpha)
                cr.move_to(box.x + 14, center - 8)
                self._show(cr, label)
            elif row.field is not None:
                self._field_row(cr, row, box, center, alpha)
            elif variable:
                # The input and output are the same value: draw it once.
                if row.input is not None:
                    self._port(cr, row.input, box.x, center, alpha, 0, False,
                               show_label=False)
                if row.output is not None:
                    self._port(cr, row.output, box.right, center, alpha,
                               row.indent, True, show_label=False)
                shown = row.output or row.input
                if shown is not None:
                    glyph = GLYPHS.get(shown.kind, "")
                    text = (f"{glyph}  " if glyph and shown.parent is None
                            else "") + shown.label
                    if shown.parent is None and (
                            shown.parts or shown.expanded):
                        text = ("\u25be " if shown.expanded else "\u25b8 ") \
                            + text
                    label = self.text.layout(cr, text, 12)
                    _rgba(cr, theme.text, alpha)
                    width, label_height = label.get_pixel_size()
                    cr.move_to(box.x + (box.w - width) / 2,
                               center - label_height / 2)
                    self._show(cr, label)
            else:
                if row.input is not None:
                    self._port(cr, row.input, box.x, center, alpha, 0, False)
                if row.output is not None:
                    self._port(cr, row.output, box.right, center, alpha,
                               row.indent, True)
            row_top += height
        if card.notes:
            note = self.text.layout(
                cr, card.notes[0], 11, width=box.w - 2 * padding,
                italic=True)
            _rgba(cr, theme.warning, alpha)
            cr.move_to(box.x + padding, row_top + 2)
            self._show(cr, note)

    def _start(self, cr, card, box, layout, state, alpha, zoom):
        theme = self.theme
        rounded(cr, box.x, box.y, box.w, box.h, box.h / 2)
        _rgba(cr, theme.card_fill, alpha)
        cr.fill_preserve()
        chosen = card.id == state.selected or card.id in state.selection
        _rgba(cr, theme.accent if chosen else theme.card_line,
              1.0 if chosen else alpha)
        cr.set_line_width(2.0 if chosen else 1.0)
        cr.stroke()
        if zoom >= TITLE_ZOOM:
            label = self.text.layout(
                cr, "End" if card.kind == "end" else "Start", 13, bold=True)
            width, height = label.get_pixel_size()
            _rgba(cr, theme.text, alpha)
            cr.move_to(box.x + 16, box.y + (box.h - height) / 2)
            self._show(cr, label)
        if card.kind == "end":
            self._flow_pin(cr, layout.anchor(card.id, FLOW_IN), alpha)
        elif card.pins:
            self._flow_pin(cr, layout.anchor(
                card.id, pin_anchor_key(card.pins[0].key)), alpha)

    def _branches(self, cr, card, box, layout, alpha):
        theme = self.theme
        base = box.y + header_height(card)
        width = box.w / 2 - 20
        for index, pin in enumerate(card.pins):
            center = base + index * ROW_H + ROW_H / 2
            label = pin.label + (f"  {pin.detail}" if pin.detail else "")
            text = self.text.layout(cr, label, 12, bold=False, width=width)
            w, h = text.get_pixel_size()
            _rgba(cr, theme.text, alpha)
            cr.move_to(box.right - 16 - w, center - h / 2)
            self._show(cr, text)
            self._flow_pin(cr, layout.anchor(
                card.id, pin_anchor_key(pin.key)), alpha)

    def _menu_button(self, cr, box, alpha, hot=False):
        """The three-dot button that opens a card's menu."""
        theme = self.theme
        rect = menu_rect(box)
        if hot:
            rounded(cr, rect.x, rect.y, rect.w, rect.h, 5)
            _rgba(cr, theme.accent, 0.22)
            cr.fill()
        _rgba(cr, theme.dim, 1.0 if hot else alpha)
        cx = rect.x + rect.w / 2
        cy = rect.y + rect.h / 2
        for offset in (-4.5, 0, 4.5):
            cr.new_sub_path()
            cr.arc(cx, cy + offset, 1.6, 0, 2 * math.pi)
        cr.fill()

    def _trash_button(self, cr, box, alpha, hot=False):
        """The small trash button on an unconnected variable card."""
        theme = self.theme
        rect = menu_rect(box)
        if hot:
            rounded(cr, rect.x, rect.y, rect.w, rect.h, 5)
            _rgba(cr, theme.error, 0.18)
            cr.fill()
        _rgba(cr, theme.error if hot else theme.dim, 1.0 if hot else alpha)
        cr.set_line_width(1.4)
        # Lid.
        cr.move_to(rect.x + 4, rect.y + 5.5)
        cr.line_to(rect.x + rect.w - 4, rect.y + 5.5)
        cr.stroke()
        # Handle.
        cr.move_to(rect.x + 8.5, rect.y + 5.5)
        cr.line_to(rect.x + 9.5, rect.y + 3.2)
        cr.line_to(rect.x + 12.5, rect.y + 3.2)
        cr.line_to(rect.x + 13.5, rect.y + 5.5)
        cr.stroke()
        # Body.
        rounded(cr, rect.x + 6, rect.y + 7, rect.w - 12, rect.h - 8, 1.6)
        cr.stroke()
        # Two slats.
        for dx in (rect.w / 2 - 1.7, rect.w / 2 + 1.7):
            cr.move_to(rect.x + dx, rect.y + 9.5)
            cr.line_to(rect.x + dx, rect.y + rect.h - 3)
        cr.stroke()

    def _open_button(self, cr, box, alpha, hot=False):
        theme = self.theme
        rect = open_rect(box)
        rounded(cr, rect.x, rect.y, rect.w, rect.h, 6)
        _rgba(cr, theme.accent if hot else theme.chip,
              1.0 if hot else alpha)
        cr.fill()
        label = self.text.layout(cr, "Open  ›", 11, bold=True)
        w, h = label.get_pixel_size()
        _rgba(cr, (1, 1, 1, 1) if hot else theme.text, alpha)
        cr.move_to(rect.x + (rect.w - w) / 2, rect.y + (rect.h - h) / 2)
        self._show(cr, label)

    def _field_row(self, cr, row, box, center, alpha):
        """One setting: its name, what it is set to, and the pins that
        variables can be wired to."""
        theme = self.theme
        item = row.field
        left = box.x + 14
        right = box.right - (18 if row.output is not None else 12)
        available = (right - left) * 0.62
        if not math.isfinite(available):
            available = 30
        label = self.text.layout(
            cr, item.label, 12, width=max(available, 30))
        label_width, height = label.get_pixel_size()
        _rgba(cr, theme.text, alpha)
        cr.move_to(left, center - height / 2)
        self._show(cr, label)
        gap = left + label_width + 8
        room = right - gap
        if room > 12:
            value = item.value or "\u2013"
            shown = self.text.layout(cr, value, 11, width=room,
                                     italic=not item.value)
            _rgba(cr, theme.dim, alpha)
            cr.move_to(gap, center - height / 2 + 0.5)
            self._show(cr, shown)
        for stub, edge_x, ports in (
                (row.input, box.x, item.in_ports),
                (row.output, box.right, item.out_ports)):
            if ports:
                for index, port in enumerate(ports):
                    point = (edge_x,
                             center + pin_offset(index, len(ports)))
                    lost = port.unresolved
                    container = (port.kind in _CONTAINERS
                                 and port.parent is None)
                    self._pin(cr, point,
                              variable_color(port.root, theme), alpha,
                              square=container, hollow=lost, warning=lost,
                              diamond=port.external)
            elif stub is not None and stub.stub:
                # Nothing touches this setting yet: an empty pin, ready to
                # take a variable.
                self._pin(cr, (edge_x, center), theme.dim, alpha,
                          hollow=True)

    def _port(self, cr, port, edge_x, center, alpha, indent, output,
              show_label=True):
        theme = self.theme
        color = variable_color(port.root, theme)
        half = 250 / 2 - 18
        size = f" {port.size}" if port.size else ""
        glyph = GLYPHS.get(port.kind, "")
        chevron = ""
        if port.parts or port.expanded:
            chevron = "▾ " if port.expanded else "▸ "
        label = chevron + (f"{glyph}  " if glyph and port.parent is None
                           else "") + port.label + size
        if port.unresolved:
            label += "  !"
        if show_label:
            layout = self.text.layout(
                cr, label, 12, width=half - indent * INDENT)
            _rgba(cr, theme.warning if port.unresolved else theme.text, alpha)
            width, height = layout.get_pixel_size()
            if output:
                x = edge_x - 14 - indent * INDENT - width
            else:
                x = edge_x + 14
            cr.move_to(x, center - height / 2)
            self._show(cr, layout)
        if output and port.parent is not None:
            # A part of a value hangs off the value above it.
            cr.move_to(edge_x - 8, center - ROW_H / 2)
            cr.line_to(edge_x - 8, center)
            _rgba(cr, color, alpha * 0.7)
            cr.set_line_width(1.0)
            cr.stroke()
        container = port.kind in _CONTAINERS and port.parent is None
        self._pin(cr, (edge_x, center), color, alpha, square=container,
                  hollow=port.unresolved, warning=port.unresolved,
                  diamond=port.external)

    def _pin(self, cr, point, color, alpha, square=False, hollow=False,
             warning=False, radius=4.5, diamond=False):
        if point is None:
            return
        x, y = point
        if diamond:
            # A variable of the project: its wire is shown when asked for.
            reach = radius + 1.5
            cr.move_to(x, y - reach)
            cr.line_to(x + reach, y)
            cr.line_to(x, y + reach)
            cr.line_to(x - reach, y)
            cr.close_path()
        elif square:
            rounded(cr, x - radius, y - radius, 2 * radius, 2 * radius, 2)
        else:
            # Text leaves a current point; without this the circle would be
            # joined to it by a line.
            cr.new_sub_path()
            cr.arc(x, y, radius, 0, 2 * math.pi)
        if hollow:
            _rgba(cr, self.theme.card_fill)
            cr.fill_preserve()
            _rgba(cr, self.theme.warning if warning else color, alpha)
            cr.set_line_width(1.6)
            cr.stroke()
        else:
            _rgba(cr, color, alpha)
            cr.fill()

    def _flow_pin(self, cr, point, alpha, hot=False):
        """The sequence pin: a small triangle pointing the way it runs."""
        if point is None:
            return
        x, y = point
        cr.move_to(x - 4, y - 5.5)
        cr.line_to(x + 5.5, y)
        cr.line_to(x - 4, y + 5.5)
        cr.close_path()
        _rgba(cr, self.theme.accent if hot else self.theme.flow,
              1.0 if hot else alpha)
        cr.fill()

    # -- wires ---------------------------------------------------------------- #
    @staticmethod
    def _curve(cr, start, end, stretch):
        x1, y1 = start
        x2, y2 = end
        reach = max(40.0, min(abs(x2 - x1) * 0.5, stretch))
        cr.move_to(x1, y1)
        cr.curve_to(x1 + reach, y1, x2 - reach, y2, x2, y2)

    def _wire_path(self, cr, points):
        """Draw a wire through every waypoint, usually a transient circle."""
        for start, end in zip(points, points[1:]):
            self._curve(cr, start, end, WIRE_CURVE)

    def _wire_visible(self, points, view):
        return any(self._visible(start, end, view)
                   for start, end in zip(points, points[1:]))

    @staticmethod
    def _elbow(cr, start, end, lane):
        """A wire that leaves to the right, runs along the gap between two
        rows of cards and comes back in from the left, with soft corners."""
        x1, y1 = start
        x2, y2 = end
        out = x1 + 18
        into = x2 - 18
        radius = 10
        cr.move_to(x1, y1)
        cr.line_to(out - radius, y1)
        cr.curve_to(out, y1, out, y1, out, y1 + radius)
        cr.line_to(out, lane - radius)
        cr.curve_to(out, lane, out, lane, out - radius, lane)
        cr.line_to(into + radius, lane)
        cr.curve_to(into, lane, into, lane, into, lane + radius)
        cr.line_to(into, y2 - radius)
        cr.curve_to(into, y2, into, y2, into + radius, y2)
        cr.line_to(x2, y2)

    @staticmethod
    def _visible(start, end, view, stretch=WIRE_CURVE):
        # A wire bends sideways beyond its endpoints; include that reach so
        # a wire crossing a tile edge is still drawn in the next tile.
        reach = max(40.0, min(abs(end[0] - start[0]) * 0.5, stretch))
        return not (max(start[0], end[0]) + reach < view.x
                    or min(start[0], end[0]) - reach > view.right
                    or max(start[1], end[1]) < view.y
                    or min(start[1], end[1]) > view.bottom)

    def flow_path(self, cr, layout, edge):
        """Trace one sequence wire; returns whether it could be placed."""
        start = layout.anchor(edge.src, pin_anchor_key(edge.kind))
        end = layout.anchor(edge.dst, FLOW_IN)
        if start is None or end is None:
            return None
        lane = None
        if end[0] < start[0] + 36:
            target = layout.boxes.get(edge.dst)
            if target is not None and target.y - V_GAP / 2 > start[1] + 10:
                lane = target.y - V_GAP / 2
        return start, end, lane

    def _flow_wire(self, cr, start, end, lane):
        if lane is not None:
            self._elbow(cr, start, end, lane)
        else:
            self._curve(cr, start, end, FLOW_CURVE)

    def _flow_edges(self, cr, level, layout, view, focus, skip, only=""):
        theme = self.theme
        cr.set_line_width(WIRE_WIDTH)
        groups = {}
        for edge in level.flow_edges:
            if not _wanted(edge, skip, only):
                continue
            placed = self.flow_path(cr, layout, edge)
            if placed is None:
                continue
            start, end, lane = placed
            if not self._visible(start, end, view):
                continue
            dimmed = focus is not None and not (
                edge.src in focus and edge.dst in focus)
            groups.setdefault(dimmed, []).append((start, end, lane))
        for dimmed, curves in groups.items():
            _rgba(cr, theme.flow, 0.25 if dimmed else 1.0)
            for start, end, lane in curves:
                self._flow_wire(cr, start, end, lane)
            cr.stroke()

    def _data_edges(self, cr, level, layout, view, state, skip, only=""):
        theme = self.theme
        chosen = state.selected
        groups = {}
        for edge in level.data_edges:
            if not _wanted(edge, skip, only) \
                    or _root_skipped(level, skip, edge.root):
                continue
            points = layout.data_wire(edge)
            if points is None or not self._wire_visible(points, view):
                continue
            related = not chosen or edge.src == chosen or edge.dst == chosen
            if edge in level.quiet and not (chosen and related):
                # Wires to the project's variables are many; they are
                # drawn for the card that is selected or pointed at.
                continue
            # A wire that crosses a good part of the canvas is background
            # until one of its cards is chosen.
            start, end = points[0], points[-1]
            far = not chosen and abs(end[0] - start[0]) + abs(
                end[1] - start[1]) > FAR_WIRE
            groups.setdefault(
                (edge.root, edge.carried, related, far), []).append(points)
        for (root, carried, related, far), wires in groups.items():
            alpha = 0.9 if related else 0.32
            if far:
                alpha = 0.42
            _rgba(cr, variable_color(root, theme), alpha)
            cr.set_line_width(WIRE_WIDTH)
            cr.set_dash([5, 4] if carried else [])
            for points in wires:
                self._wire_path(cr, points)
            cr.stroke()
        cr.set_dash([])

    # -- what changes while the picture stays -------------------------------- #
    def paint_overlay(self, cr, level, layout, view, state, overlay,
                      edges_of):
        """Hover, the running action and a wire being dragged, on top."""
        theme = self.theme
        hover = overlay.hover
        cr.set_tolerance(0.8)
        moving_cards = tuple(getattr(overlay, "moving_cards", ()) or ())
        moving_token = getattr(overlay, "moving_token", "")
        if moving_token:
            self.paint_moving_token(
                cr, level, layout, view, moving_token,
                getattr(overlay, "moving_token_offset", (0.0, 0.0)))
        elif moving_cards:
            self.paint_moving_cards(
                cr, level, layout, view, state, moving_cards,
                getattr(overlay, "moving_offset", (0.0, 0.0)))
        elif overlay.moving:
            self.paint_moving(cr, level, layout, view, state, overlay.moving,
                              getattr(overlay, "moving_offset", (0.0, 0.0)))
        if hover is not None and hover.kind == "wire":
            self._wire_highlight(cr, layout, view, hover.key)
        elif hover is not None and hover.card != overlay.moving \
                and hover.card not in moving_cards \
                and hover.card != moving_token:
            card = level.cards.get(hover.card)
            box = layout.boxes.get(hover.card)
            if card is not None and box is not None:
                if hover.kind in ("card", "branch") \
                        and hover.card != state.selected:
                    self._outline(cr, box, theme.text, 1.6)
                    cr.set_line_width(3.0)
                    for edge in edges_of.get(hover.card, ()):
                        self._hover_wire(cr, layout, view, edge)
                elif hover.kind == "open":
                    self._open_button(cr, box, 1.0, hot=True)
                elif hover.kind == "menu":
                    self._menu_button(cr, box, 1.0, hot=True)
                elif hover.kind == "trash":
                    self._trash_button(cr, box, 1.0, hot=True)
                elif hover.kind == "token":
                    point = self._token_point(level, layout, hover.card)
                    if point is not None:
                        cr.new_sub_path()
                        cr.arc(point[0], point[1], 11, 0, 2 * math.pi)
                        _rgba(cr, theme.accent, 1.0)
                        cr.set_line_width(2.0)
                        cr.stroke()
                elif hover.kind == "port":
                    cr.set_line_width(3.0)
                    for edge in self._port_edges(
                            card, hover, edges_of.get(hover.card, ())):
                        self._hover_wire(cr, layout, view, edge)
                    if hover.near:
                        self._ring(cr, layout, hover)
                elif hover.kind in ("pin", "flow_in") and hover.near:
                    self._ring(cr, layout, hover)
        marquee = getattr(overlay, "marquee", None)
        if marquee is not None:
            x1, y1, x2, y2 = marquee
            x, y = min(x1, x2), min(y1, y2)
            width, height = abs(x2 - x1), abs(y2 - y1)
            _rgba(cr, theme.accent, 0.12)
            cr.rectangle(x, y, width, height)
            cr.fill()
            _rgba(cr, theme.accent, 0.9)
            cr.set_line_width(1.4)
            cr.set_dash([6, 4])
            cr.rectangle(x, y, width, height)
            cr.stroke()
            cr.set_dash([])
        if overlay.running and overlay.running in layout.boxes:
            self._outline(cr, layout.boxes[overlay.running],
                          theme.accent, 3.0)
        if overlay.wire is not None:
            self._preview(cr, layout, overlay.wire)

    @staticmethod
    def _port_edges(card, hover, edges):
        """The wires of the pin pointed at; for a variable on a card that
        stands for variables, the wires of every part of it."""
        side, root = hover.key[0], hover.key[1]
        whole = card.kind in BOUNDARY_KINDS
        found = []
        for edge in edges:
            for card_id, key in ((edge.src, edge.src_key),
                                 (edge.dst, edge.dst_key)):
                if card_id != hover.card or key[0] != side:
                    continue
                if key == hover.key or (whole and key[1] == root):
                    found.append(edge)
                    break
        return found

    def _hover_wire(self, cr, layout, view, edge):
        points = layout.data_wire(edge)
        if points is None or not self._wire_visible(points, view):
            return
        _rgba(cr, variable_color(edge.root, self.theme), 1.0)
        cr.set_dash([5, 4] if edge.carried else [])
        self._wire_path(cr, points)
        cr.stroke()
        cr.set_dash([])

    def _ring(self, cr, layout, hit):
        if hit.kind == "flow_in":
            point = layout.anchor(hit.card, FLOW_IN)
        elif hit.kind == "pin":
            point = layout.anchor(hit.card, pin_anchor_key(hit.key))
        else:
            point = layout.anchor(hit.card, hit.key)
        if point is None:
            return
        cr.new_sub_path()
        cr.arc(point[0], point[1], 8.5, 0, 2 * math.pi)
        _rgba(cr, self.theme.accent, 1.0)
        cr.set_line_width(2.0)
        cr.stroke()

    def _preview(self, cr, layout, wire):
        start, end, color_key, target = wire
        if color_key == "flow":
            color = self.theme.flow
        else:
            color = variable_color(color_key, self.theme)
        _rgba(cr, color, 1.0)
        cr.set_line_width(2.4)
        cr.set_dash([6, 4])
        self._curve(cr, start, end, 240)
        cr.stroke()
        cr.set_dash([])
        if target is not None:
            box = layout.boxes.get(target.card)
            if box is not None:
                self._outline(cr, box, self.theme.accent, 2.4)
            if target.kind in ("port", "flow_in", "pin"):
                self._ring(cr, layout, target)

    def _outline(self, cr, box, color, width):
        if box is None:
            return
        rounded(cr, box.x, box.y, box.w, box.h, 8)
        _rgba(cr, color)
        cr.set_line_width(width)
        cr.stroke()
