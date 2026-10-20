# -*- coding: utf-8 -*-
"""Where each card of a level goes, and where its wires attach.

Actions run left to right.  A card that has been dragged somewhere keeps its
place (``graph_pos`` on its action); every other card is placed
automatically: a long list wraps onto further rows like text, and the paths
of an If are stacked beside it.  Variable cards follow the action that uses
them and stack underneath it, so their wires stay short.  All numbers are in
graph units; the view scales them.
"""

import math
from dataclasses import dataclass, field

from webstudio.graph.geometry import finite_point
from webstudio.graph.grid import ACTION_COLUMNS, action_grid, pack, unit_span
from webstudio.graph.level import (
    CHILD_ROW_LIMIT, END, INPUTS, OUTPUTS, SOURCE, START, TransientToken,
)

CARD_W = 250
TITLE_H = 30
SUBTITLE_H = 18
ROW_H = 22
CARD_PAD = 8
H_GAP = 64
V_GAP = 44
LANE_GAP = 20
# Extra room on both sides so a wire that bows out from the last card is
# not clipped by the edge of the canvas.
MARGIN = 140
TOP = 48
# Each row alternates action and variable columns: at most four action
# columns, with a variable column before, between and after them.
VAR_COL_GAP = 40
# Variable cards in one column almost touch.
VAR_STACK_GAP = 3
# A transient-value circle takes a slot in a variable column like a card.
TOKEN_SLOT = 24.0
# Kept for the detached-card shelf, which still wraps by width.
WRAP_WIDTH = 4 * CARD_W + 3 * H_GAP
INDENT = 14
START_W = 96
START_H = 34
PIN_HIT = 11
OPEN_W = 54
OPEN_H = 20
MENU_W = 22
MENU_H = 18
MENU_GAP = 6

FLOW_IN = "flow_in"


def pin_anchor_key(pin_key):
    return "pin:" + str(pin_key)


@dataclass
class Box:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self):
        return self.x + self.w

    @property
    def bottom(self):
        return self.y + self.h

    def contains(self, x, y, slack=0.0):
        return (self.x - slack <= x <= self.right + slack
                and self.y - slack <= y <= self.bottom + slack)

    def intersects(self, other):
        return not (self.right < other.x or other.right < self.x
                    or self.bottom < other.y or other.bottom < self.y)


@dataclass
class Row:
    """One line of ports on a card: an input on the left, an output on the
    right, either may be missing."""

    input: object = None
    output: object = None
    indent: int = 0
    # The setting this row shows, for a row that is one.
    field: object = None
    # A placeholder for further child rows.
    more: bool = False


# Two variables in one expression need two pins on the same row.  They are
# stacked down the left edge, and the row grows just enough to keep them
# apart without touching the rows above and below.
PIN_STEP = 12


def row_pin_count(row):
    """How many pins one row shows on its busiest side."""
    field = getattr(row, "field", None)
    if field is None:
        return 1
    return max(1, len(field.in_ports), len(field.out_ports))


def row_height(row):
    return ROW_H + (row_pin_count(row) - 1) * PIN_STEP


def rows_height(rows):
    return sum(row_height(row) for row in rows)


def pin_offset(index, count):
    """Where pin ``index`` of ``count`` sits around a row's centre."""
    return (index - (count - 1) / 2) * PIN_STEP


@dataclass
class Layout:
    width: float = 0.0
    height: float = 0.0
    boxes: dict = field(default_factory=dict)
    rows: dict = field(default_factory=dict)
    # ``(card id, key) -> (x, y)`` for port keys, ``FLOW_IN`` and the paths
    # (see :func:`pin_anchor_key`).
    anchors: dict = field(default_factory=dict)
    order: list = field(default_factory=list)
    # Transient-value token centres in graph units.
    tokens: dict = field(default_factory=dict)
    # The same centres by variable root, so a wire can be routed through
    # the circle that names it.
    token_roots: dict = field(default_factory=dict)

    def anchor(self, card_id, key):
        return self.anchors.get((card_id, key))

    def data_wire(self, edge):
        """The points of one value wire, with a transient circle in between."""
        start = self.anchor(edge.src, edge.src_key)
        end = self.anchor(edge.dst, edge.dst_key)
        if start is None or end is None:
            return None
        middle = self.token_roots.get(str(edge.root))
        return (start, end) if middle is None else (start, middle, end)

    def card_at(self, x, y, slack=0.0):
        for card_id in reversed(self.order):
            box = self.boxes.get(card_id)
            if box is not None and box.contains(x, y, slack):
                return card_id
        return None


def _variable_rows(card):
    """Rows of the project's variables: what is read from a variable and
    what is written to it share a line."""
    roots = sorted({port.root for port in list(card.outputs)
                    + list(card.inputs)}, key=str.lower)
    rows = []
    for root in roots:
        written = []
        for port in card.inputs:
            if port.root == root:
                written.append((port, 0))
                written.extend((child, 1) for child in port.children)
        shown = []
        for port in card.outputs:
            if port.root == root:
                shown.append((port, 0))
                shown.extend((child, 1) for child in port.children)
        hidden_children = 0
        limit = CHILD_ROW_LIMIT + 1
        if len(shown) > limit or len(written) > limit:
            hidden_children = max(len(shown), len(written)) - limit
            shown = shown[:limit]
            written = written[:limit]
        for index in range(max(len(written), len(shown))):
            row = Row()
            if index < len(written):
                row.input, indent = written[index]
                row.indent = indent
            if index < len(shown):
                row.output, indent = shown[index]
                row.indent = max(row.indent, indent)
            rows.append(row)
        if hidden_children:
            rows.append(Row(more=True))
    return rows


def _field_rows(card):
    """A row for every setting, then the ports no setting owns.

    Under a setting that fills a dictionary or list come the parts of it that
    are read.  Ports that belong to no setting (what a block sums up from
    inside it) follow.
    """
    rows = []
    taken = set()
    for item in card.fields:
        rows.append(Row(input=item.pin_in, output=item.pin_out, field=item))
        for port in item.in_ports + item.out_ports:
            taken.add(id(port))
        for port in item.out_ports:
            for child in port.children:
                rows.append(Row(output=child, indent=1))
                taken.add(id(child))
    inputs = [Row(input=port) for port in card.inputs
              if id(port) not in taken]
    outputs = []
    for port in card.outputs:
        if id(port) in taken:
            continue
        outputs.append((port, 0))
        for child in port.children:
            outputs.append((child, 1))
    for index in range(max(len(inputs), len(outputs))):
        row = inputs[index] if index < len(inputs) else Row()
        if index < len(outputs):
            row.output, row.indent = outputs[index]
        rows.append(row)
    return rows


def card_rows(card):
    """The port rows of a card, parts of a value under the value."""
    if card.kind in ("source", "variable"):
        return _variable_rows(card)
    if card.fields:
        return _field_rows(card)
    inputs = [Row(input=port) for port in card.inputs]
    outputs = []
    for port in card.outputs:
        outputs.append((port, 0))
        for child in port.children:
            outputs.append((child, 1))
    rows = []
    for index in range(max(len(inputs), len(outputs))):
        row = inputs[index] if index < len(inputs) else Row()
        if index < len(outputs):
            row.output, row.indent = outputs[index]
        rows.append(row)
    return rows


def header_height(card):
    return TITLE_H + (SUBTITLE_H if card.subtitle else 0)


def branch_rows(card):
    return len(card.pins) if card.kind == "branch" else 0


def variable_card_width(card):
    """Just enough room for the variable name, its menu button and a size."""
    if any(port.children for port in list(card.inputs) + list(card.outputs)):
        return CARD_W
    chars = len(str(card.title)) * 8 + 32 + 16
    return max(90, int(20 + chars + 10))


def card_size(card):
    if card.kind in ("start", "end"):
        return START_W, START_H
    height = header_height(card) + branch_rows(card) * ROW_H
    rows = card_rows(card)
    if rows:
        height += rows_height(rows)
        if card.notes:
            height += ROW_H
        height += CARD_PAD
    else:
        height += 4
    width = variable_card_width(card) if card.kind == "variable" else CARD_W
    return width, height


def menu_rect(box):
    """The menu button at the right of a card's title."""
    return Box(box.right - 10 - MENU_W, box.y + (TITLE_H - MENU_H) / 2,
               MENU_W, MENU_H)


def open_rect(box):
    """The Open button of a block, left of the menu button."""
    return Box(box.right - 10 - MENU_W - MENU_GAP - OPEN_W,
               box.y + (TITLE_H - OPEN_H) / 2, OPEN_W, OPEN_H)


def data_top(card, box):
    return box.y + header_height(card) + branch_rows(card) * ROW_H


def stored_position(card, positions=None):
    """A validated saved position for ``card``.

    ``positions`` is the view-state map and takes precedence over the legacy
    ``graph_pos`` on an action.  Invalid values are ignored so the card falls
    back to automatic placement.
    """
    saved = getattr(card, "saved_position", None) or None
    if positions is not None and card.id in positions:
        saved = positions[card.id]
    if saved is None:
        action = card.action
        saved = action.get("graph_pos") if isinstance(action, dict) else None
    return finite_point(saved)


class _Placer:
    def __init__(self):
        self.sizes = {}
        self.boxes = {}
        self.token_positions = {}
        # The top and right edge of each action row, including path contents
        # and variable cards.  The terminals use the same row coordinates as
        # the action cards on either end of the flow.
        self.row_tops = []
        self.row_rights = []
        # Where each variable column starts, kept after the rows are packed
        # so the column order can be improved without changing its height.
        self.group_tops = {}

    def lane_size(self, units, wrap):
        width = height = 0.0
        x = y = row_h = 0.0
        for unit in units:
            w, h = self.measure(unit)
            if x > 0 and x + w > wrap:
                x = 0.0
                y += row_h + V_GAP
                row_h = 0.0
            x += w
            row_h = max(row_h, h)
            width = max(width, x)
            x += H_GAP
        if units:
            height = y + row_h
        return width, height

    @staticmethod
    def _stack_height(cards):
        cards = tuple(cards or ())
        if not cards:
            return 0.0
        height = sum(_slot_size(card)[1] for card in cards)
        return height + VAR_STACK_GAP * (len(cards) - 1)

    def measure(self, unit):
        cached = self.sizes.get(unit.card.id)
        if cached is not None:
            return cached
        width, height = card_size(unit.card)
        lanes = [inner for _pin, inner in unit.branches if inner]
        if lanes:
            inner_w = 0.0
            inner_h = 0.0
            for inner in lanes:
                w, h = self.lane_size(inner, 10 ** 9)
                inner_w = max(inner_w, w)
                inner_h += h
            inner_h += LANE_GAP * (len(lanes) - 1)
            width += H_GAP + inner_w
            height = max(height, inner_h)
        self.sizes[unit.card.id] = (width, height)
        return width, height

    def place_list(self, units, x0, y0, wrap, action_x=None, column=0):
        x, y = x0, y0
        row_h = 0.0
        current = column
        for unit in units:
            w, h = self.measure(unit)
            if action_x is not None and current < len(action_x):
                x = action_x[current]
            elif x > x0 and (x - x0) + w > wrap:
                x = x0
                y += row_h + V_GAP
                row_h = 0.0
            self.place(unit, x, y, action_x, current)
            current += max(1, unit_span(unit))
            x += w + H_GAP
            row_h = max(row_h, h)
        return y + row_h

    def place(self, unit, x, y, action_x=None, column=0):
        card = unit.card
        width, height = card_size(card)
        self.boxes[card.id] = Box(x, y, width, height)
        lane_column = column + 1
        if action_x is not None and lane_column < len(action_x):
            lane_x = action_x[lane_column]
        else:
            lane_x = x + width + H_GAP
        lane_y = y
        for _pin, inner in unit.branches:
            if not inner:
                continue
            bottom = self.place_list(
                inner, lane_x, lane_y, 10 ** 9, action_x, lane_column)
            lane_y = bottom + LANE_GAP

    def _row_metrics(self, action_sizes, groups, row, y, columns=None):
        """How far a row drops so tall variable columns can centre on it."""
        columns = list(columns if columns is not None
                       else range(len(action_sizes)))
        action_centers = {
            column: y + height / 2
            for column, (_width, height) in zip(columns, action_sizes)
        }
        fallback = (sum(action_centers.values()) / len(action_centers)
                    if action_centers else None)
        stack_heights = []
        stack_tops = []
        for column in range(ACTION_COLUMNS + 1):
            height = self._stack_height(groups.get((row, column)))
            stack_heights.append(height)
            if not height:
                stack_tops.append(None)
                continue
            centres = [action_centers[column - 1]
                       if column - 1 in action_centers else None,
                       action_centers[column]
                       if column in action_centers else None]
            centres = [centre for centre in centres if centre is not None]
            if centres:
                centre = sum(centres) / len(centres)
            elif fallback is not None:
                centre = fallback
            else:
                stack_tops.append(y)
                continue
            stack_tops.append(centre - height / 2)
        shift = max([y - top for top in stack_tops if top is not None]
                    + [0.0])
        action_top = y + shift
        bottoms = [action_top + height for _width, height in action_sizes]
        placed_tops = []
        for height, top in zip(stack_heights, stack_tops):
            if top is None:
                placed_tops.append(None)
                continue
            moved = top + shift
            placed_tops.append(moved)
            bottoms.append(moved + height)
        return shift, action_top, placed_tops, max(bottoms + [0.0]) - y

    def top_shift(self, units, groups):
        """Drop the first row when its variable columns reach above ``TOP``."""
        first_row = pack(units)[0] if units else []
        sizes = [self.measure(unit) for unit, _column in first_row]
        columns = [column for _unit, column in first_row]
        shift, _top, _stacks, _height = self._row_metrics(
            sizes, groups, 0, 0.0, columns)
        return shift

    def place_grid(self, units, groups, fixed, x0, y0):
        """Place packed rows of actions with variable columns between them."""
        rows = pack(units)
        group_rows = max((row for row, _column in groups), default=-1) + 1
        row_count = max(len(rows), group_rows)
        # One shared grid keeps the four action columns and five variable
        # columns aligned from row to row.  An unused column still reserves
        # its width so the arrow path stays straight.
        grid = action_grid(units)
        action_widths = [0.0] * ACTION_COLUMNS
        for unit in (inner for root in units for inner in root.walk()):
            position = grid.get(unit.card.id)
            if position is None:
                continue
            _row, column = position
            if 0 <= column < ACTION_COLUMNS:
                action_widths[column] = max(action_widths[column],
                                            card_size(unit.card)[0])
        var_widths = [0.0] * (ACTION_COLUMNS + 1)
        for cards in groups.values():
            for card in cards:
                column = int(getattr(card, "grid_col", -1))
                if 0 <= column < len(var_widths):
                    var_widths[column] = max(var_widths[column],
                                             _slot_size(card)[0])
        var_x = []
        action_x = []
        x = x0
        for column in range(ACTION_COLUMNS + 1):
            var_x.append(x)
            x += var_widths[column] + VAR_COL_GAP
            if column < ACTION_COLUMNS:
                action_x.append(x)
                x += action_widths[column] + VAR_COL_GAP

        y = y0
        self.row_tops = []
        self.row_rights = []
        for row in range(row_count):
            action_row = rows[row] if row < len(rows) else []
            sizes = [self.measure(unit) for unit, _column in action_row]
            columns = [column for _unit, column in action_row]
            _shift, action_top, stack_tops, row_h = self._row_metrics(
                sizes, groups, row, y, columns)
            placed = []
            slot_rights = []
            for column in range(ACTION_COLUMNS + 1):
                cards = groups.get((row, column)) or ()
                card_y = stack_tops[column] if stack_tops[column] is not None \
                    else y
                if cards:
                    self.group_tops[(row, column)] = card_y
                centre = var_x[column] + var_widths[column] / 2
                for card in cards:
                    width, height = _slot_size(card)
                    if card.id not in fixed:
                        if isinstance(card, TransientToken):
                            self.token_positions[card.id] = (
                                centre, card_y + height / 2)
                            slot_rights.append(centre + width / 2)
                        else:
                            self.boxes[card.id] = Box(
                                centre - width / 2, card_y, width, height)
                            placed.append(card.id)
                    # Keep the slot even when the card was moved by hand, so
                    # dragging one card never shifts its neighbours.
                    card_y += height + VAR_STACK_GAP
            for unit, column in action_row:
                self.place(unit, action_x[column], action_top,
                           action_x, column)
                placed.extend(inner.card.id for inner in unit.walk())
            right = max(
                [self.boxes[card_id].right for card_id in placed
                 if card_id in self.boxes] + slot_rights, default=x0)
            self.row_tops.append(action_top)
            self.row_rights.append(right)
            y += row_h + V_GAP
        return y - V_GAP if row_count else y0

    def sort_variable_columns(self, groups, fixed, level):
        """Order each column by the average height of its wire ends.

        Items only move between slots in the same column.  A column with a
        hand-placed item keeps its saved order, so dragging one card never
        shifts its neighbours.
        """
        for (row, column), items in groups.items():
            if not items or any(item.id in fixed for item in items):
                continue
            order = {item.id: self._wire_order(item, level) for item in items}
            items.sort(key=lambda item: (order[item.id], item.id))
            top = self.group_tops.get((row, column))
            if top is None:
                continue
            y = top
            for item in items:
                width, height = _slot_size(item)
                if isinstance(item, TransientToken):
                    point = self.token_positions.get(item.id)
                    if point is not None:
                        self.token_positions[item.id] = (
                            point[0], y + height / 2)
                else:
                    box = self.boxes.get(item.id)
                    if box is not None:
                        self.boxes[item.id] = Box(box.x, y, width, height)
                y += height + VAR_STACK_GAP

    def _wire_order(self, item, level):
        """The average height of the other ends of an item's wires."""
        points = []
        for edge in level.data_edges:
            if isinstance(item, TransientToken):
                if edge.root != item.root:
                    continue
                ends = ((edge.src, edge.src_key),
                        (edge.dst, edge.dst_key))
            elif edge.src == item.id:
                ends = ((edge.dst, edge.dst_key),)
            elif edge.dst == item.id:
                ends = ((edge.src, edge.src_key),)
            else:
                continue
            for card_id, key in ends:
                card = level.cards.get(card_id)
                box = self.boxes.get(card_id)
                if card is not None and box is not None:
                    points.append(self._port_y(card, key, box))
        return sum(points) / len(points) if points else math.inf

    @staticmethod
    def _port_y(card, key, box):
        """The height a wire end would have on a card, before anchoring."""
        top = data_top(card, box)
        for row in card_rows(card):
            height = row_height(row)
            centre = top + height / 2
            if row.field is not None:
                for index, port in enumerate(row.field.in_ports):
                    if port is not None and port.key == key:
                        return centre + pin_offset(
                            index, len(row.field.in_ports))
                for index, port in enumerate(row.field.out_ports):
                    if port is not None and port.key == key:
                        return centre + pin_offset(
                            index, len(row.field.out_ports))
                for port in (row.field.in_stub, row.field.out_stub):
                    if port is not None and port.key == key:
                        return centre
            else:
                for port in (row.input, row.output):
                    if port is not None and port.key == key:
                        return centre
            top += height
        return box.y + box.h / 2


def _slot_size(item):
    """The room an item needs in a variable column."""
    if isinstance(item, TransientToken):
        return TOKEN_SLOT, TOKEN_SLOT
    return card_size(item)


def _saved_point(item_id, positions):
    if not isinstance(positions, dict):
        return None
    return finite_point(positions.get(str(item_id)))


def _token_cell(token, level, grid):
    """The variable column just after the action that writes the value."""
    owner = level.owner.get(token.src, "")
    position = grid.get(owner)
    if position is None:
        return None
    row, column = position
    return row, min(column + 1, ACTION_COLUMNS)


def _grid_groups(cards, tokens, positions, level):
    """Cards and transient circles grouped by their grid row and column.

    Hand-placed items stay in their group as a reserved slot.  That keeps the
    automatic columns from reflowing whenever the user drags one; only the
    auto-arrange button clears those saved positions.
    """
    groups = {}
    fixed = set()
    loose = []
    for card in cards.values():
        if card.kind != "variable":
            continue
        saved = stored_position(card, positions) is not None
        row = int(getattr(card, "grid_row", -1))
        column = int(getattr(card, "grid_col", -1))
        if row >= 0 and column >= 0:
            groups.setdefault((row, column), []).append(card)
            if saved:
                fixed.add(card.id)
        elif not saved:
            loose.append(card)
    if loose:
        groups.setdefault((0, 0), []).extend(loose)
    grid = action_grid(level.units) if tokens else {}
    for token in tokens:
        cell = _token_cell(token, level, grid)
        if cell is None:
            continue
        token.grid = cell
        groups.setdefault(cell, []).append(token)
        if _saved_point(token.id, positions) is not None:
            fixed.add(token.id)
    for values in groups.values():
        values.sort(key=lambda item: (
            str(getattr(item, "title", "") or getattr(item, "root", "")).lower(),
            item.id))
    return groups, fixed


def layout_level(level, wrap_width=WRAP_WIDTH, positions=None):
    """Place every card of ``level``.

    ``positions`` maps card and transient-circle ids to view-state
    coordinates.  Action positions migrated out of the action dictionaries
    arrive here.
    """
    layout = Layout()
    cards = level.cards
    tokens = list(getattr(level, "tokens", ()))
    groups, fixed = _grid_groups(cards, tokens, positions, level)
    placer = _Placer()
    start = cards[START]

    top = TOP + placer.top_shift(level.units, groups)
    side = []
    for card_id in (INPUTS, SOURCE):
        if card_id in cards:
            side.append(cards[card_id])
    column = max([card_size(card)[0] for card in [start] + side] + [0])
    x0 = MARGIN + column + H_GAP

    bottom = placer.place_grid(level.units, groups, fixed, x0, top)

    # Start and End are placed from the same row coordinates as the action
    # cards they follow or precede.  Start sits in the left column above the
    # inputs; End sits after the final row, not after the widest row above it.
    start_y = placer.row_tops[0] if placer.row_tops else top
    width, height = card_size(start)
    start_box = Box(MARGIN, start_y, width, height)
    placer.boxes[START] = start_box
    y = start_box.bottom + V_GAP
    for card in side:
        width, height = card_size(card)
        placer.boxes[card.id] = Box(MARGIN, y, width, height)
        y += height + V_GAP
    side_bottom = max(
        start_box.bottom, y - V_GAP if side else start_box.bottom)
    for card in cards.values():
        if card.kind == "variable" and card.id not in placer.boxes:
            width, height = card_size(card)
            placer.boxes[card.id] = Box(MARGIN, top, width, height)
    # Actions outside the order get their own shelf below the workflow, so
    # they keep their pins without sitting in the arrow's path.
    detached_cards = [card for card in cards.values()
                      if getattr(card, "out_of_tree", False)
                      and card.kind in ("action", "block", "branch")]
    shelf_y = max(bottom, side_bottom) + V_GAP * 2
    shelf_x, shelf_row = x0, 0.0
    for card in detached_cards:
        width, height = card_size(card)
        if shelf_x > x0 and (shelf_x - x0) + width > wrap_width:
            shelf_x = x0
            shelf_y += shelf_row + V_GAP
            shelf_row = 0.0
        placer.boxes[card.id] = Box(shelf_x, shelf_y, width, height)
        shelf_x += width + H_GAP
        shelf_row = max(shelf_row, height)
    reach = max([box.right for box in placer.boxes.values()] + [x0])
    if OUTPUTS in cards:
        width, height = card_size(cards[OUTPUTS])
        placer.boxes[OUTPUTS] = Box(reach + H_GAP, TOP, width, height)
        reach = max(reach, placer.boxes[OUTPUTS].right)
    if END in cards:
        width, height = card_size(cards[END])
        if placer.row_tops:
            end_y = placer.row_tops[-1]
            end_x = placer.row_rights[-1] + H_GAP
        else:
            end_y = start_y
            end_x = max(
                [box.right for box in placer.boxes.values()] + [x0]) + H_GAP
        placer.boxes[END] = Box(end_x, end_y, width, height)
        reach = max(reach, placer.boxes[END].right)

    placer.sort_variable_columns(groups, fixed, level)

    order = [START]
    order += [card_id for card_id in (INPUTS, SOURCE) if card_id in cards]
    order += [unit.card.id for unit in level.all_units()]
    order += [card.id for card in detached_cards]
    order += [card_id for card_id, card in cards.items()
              if card.kind == "variable"]
    if END in cards:
        order.append(END)
    if OUTPUTS in cards:
        order.append(OUTPUTS)
    layout.order = order

    for card_id in order:
        card = cards.get(card_id)
        box = placer.boxes.get(card_id)
        if card is None or box is None:
            raise ValueError(f"Layout has no box for card '{card_id}'.")
        saved = stored_position(card, positions)
        if saved is not None:
            box = Box(saved[0], saved[1], box.w, box.h)
        layout.boxes[card_id] = box
        anchor_card(layout, card, box)

    for token in tokens:
        point = _saved_point(token.id, positions)
        if point is None:
            point = placer.token_positions.get(token.id)
        if point is None:
            start = layout.anchor(token.src, token.src_key)
            end = layout.anchor(token.dst, token.dst_key)
            if start is not None and end is not None:
                point = ((start[0] + end[0]) / 2,
                         (start[1] + end[1]) / 2)
        if point is not None and all(math.isfinite(value)
                                     for value in point):
            layout.tokens[token.id] = point
            layout.token_roots[str(token.root)] = point

    right = max(box.right for box in layout.boxes.values())
    low = max(box.bottom for box in layout.boxes.values())
    points = list(layout.tokens.values())
    if points:
        right = max(right, max(point[0] for point in points)
                    + TOKEN_SLOT / 2)
        low = max(low, max(point[1] for point in points) + TOKEN_SLOT / 2)
    layout.width = max(right, MARGIN) + MARGIN
    layout.height = max(low, bottom, MARGIN) + MARGIN
    return layout


def anchor_card(layout, card, box):
    layout.rows[card.id] = rows = card_rows(card)
    top = data_top(card, box)
    for row in rows:
        height = row_height(row)
        center = top + height / 2
        if row.field is not None:
            # Every variable a setting reads or fills gets its own pin on
            # the row, so a condition with two variables has two wire ends.
            for index, port in enumerate(row.field.in_ports):
                layout.anchors[(card.id, port.key)] = (
                    box.x, center + pin_offset(
                        index, len(row.field.in_ports)))
            for index, port in enumerate(row.field.out_ports):
                layout.anchors[(card.id, port.key)] = (
                    box.right, center + pin_offset(
                        index, len(row.field.out_ports)))
            if not row.field.in_ports and row.field.in_stub is not None:
                layout.anchors[(card.id, row.field.in_stub.key)] = (
                    box.x, center)
            if not row.field.out_ports and row.field.out_stub is not None:
                layout.anchors[(card.id, row.field.out_stub.key)] = (
                    box.right, center)
        else:
            if row.input is not None:
                layout.anchors[(card.id, row.input.key)] = (box.x, center)
            if row.output is not None:
                layout.anchors[(card.id, row.output.key)] = (
                    box.right, center)
        top += height
    middle = box.y + (box.h / 2 if card.kind in ("start", "end")
                      else TITLE_H / 2)
    if card.flows:
        layout.anchors[(card.id, FLOW_IN)] = (box.x, middle)
    if card.kind == "branch":
        base = box.y + header_height(card)
        for index, pin in enumerate(card.pins):
            layout.anchors[(card.id, pin_anchor_key(pin.key))] = (
                box.right, base + index * ROW_H + ROW_H / 2)
    elif card.pins:
        layout.anchors[(card.id, pin_anchor_key(card.pins[0].key))] = (
            box.right, middle)


@dataclass(frozen=True)
class Hit:
    """What is under a point of the canvas."""

    kind: str                   # card | open | flow_in | pin | port | branch | token | wire
    card: str
    key: object = None
    port: object = None
    # On the pin itself, rather than on the line of the port.
    near: bool = False


def _near(point, x, y):
    return point is not None and (
        (point[0] - x) ** 2 + (point[1] - y) ** 2 <= PIN_HIT ** 2)


def _curve_point(start, end, t):
    """The point on a wire's Bezier, matching the painter's curve."""
    x1, y1 = start
    x2, y2 = end
    reach = max(40.0, min(abs(x2 - x1) * 0.5, 240))
    c1x, c1y = x1 + reach, y1
    c2x, c2y = x2 - reach, y2
    back = 1 - t
    x = (back ** 3 * x1 + 3 * back * back * t * c1x
         + 3 * back * t * t * c2x + t ** 3 * x2)
    y = (back ** 3 * y1 + 3 * back * back * t * c1y
         + 3 * back * t * t * c2y + t ** 3 * y2)
    return x, y


def _segment_distance(a, b, x, y):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    if length <= 0:
        return math.hypot(a[0] - x, a[1] - y)
    t = max(0.0, min(1.0, ((x - a[0]) * dx + (y - a[1]) * dy) / length))
    return math.hypot(a[0] + t * dx - x, a[1] + t * dy - y)


def _curve_distance(start, end, x, y):
    """How far a point is from a drawn wire."""
    previous = start
    closest = float("inf")
    for step in range(1, 25):
        point = _curve_point(start, end, step / 24)
        closest = min(closest, _segment_distance(previous, point, x, y))
        previous = point
    return closest


def _wire_hit(level, layout, x, y):
    """The data wire under the point, if any."""
    for edge in getattr(level, "data_edges", ()):
        points = layout.data_wire(edge)
        if points is None:
            continue
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        if not (min(xs) - PIN_HIT <= x <= max(xs) + PIN_HIT
                and min(ys) - PIN_HIT <= y <= max(ys) + PIN_HIT):
            continue
        for start, end in zip(points, points[1:]):
            if _curve_distance(start, end, x, y) <= PIN_HIT:
                return Hit("wire", "", edge)
    return None


def hit_test(level, layout, x, y):
    """The part of a card under ``(x, y)``, or ``None``."""
    for token in getattr(level, "tokens", ()):
        point = layout.tokens.get(token.id)
        if point is None:
            start = layout.anchor(token.src, token.src_key)
            end = layout.anchor(token.dst, token.dst_key)
            if start is None or end is None:
                continue
            point = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
        if _near(point, x, y) or (
                math.isfinite(x) and math.isfinite(y)
                and Box(point[0] - PIN_HIT, point[1] - PIN_HIT,
                        2 * PIN_HIT, 2 * PIN_HIT).contains(x, y)):
            return Hit("token", token.id)
    card_id = layout.card_at(x, y, slack=PIN_HIT)
    if card_id is None:
        return _wire_hit(level, layout, x, y)
    card = level.cards.get(card_id)
    box = layout.boxes.get(card_id)
    if card is None or box is None:
        return None
    if _near(layout.anchor(card_id, FLOW_IN), x, y) and card.flows:
        return Hit("flow_in", card_id)
    for pin in card.pins:
        point = layout.anchor(card_id, pin_anchor_key(pin.key))
        if _near(point, x, y):
            return Hit("pin", card_id, pin.key, near=True)
    for row in layout.rows.get(card_id, ()):
        if row.field is not None:
            ports = list(row.field.in_ports) + list(row.field.out_ports)
            if not row.field.in_ports and row.field.in_stub is not None:
                ports.append(row.field.in_stub)
            if not row.field.out_ports and row.field.out_stub is not None:
                ports.append(row.field.out_stub)
        else:
            ports = [row.input, row.output]
        for port in ports:
            if port is not None and _near(
                    layout.anchor(card_id, port.key), x, y):
                return Hit("port", card_id, port.key, port, near=True)
    if not box.contains(x, y):
        return None
    if card.kind == "variable":
        # Variable cards have no menu.  Only an instance with no wires can
        # be removed, and only then is the trash button there to click.
        if not level.card_connected(card_id) \
                and menu_rect(box).contains(x, y):
            return Hit("trash", card_id)
    elif card.kind not in ("start", "end") and menu_rect(box).contains(x, y):
        return Hit("menu", card_id)
    if card.openable and open_rect(box).contains(x, y):
        return Hit("open", card_id)
    if card.kind == "branch":
        base = box.y + header_height(card)
        if math.isfinite(y - base):
            index = int((y - base) // ROW_H)
            if 0 <= index < len(card.pins) and y >= base:
                return Hit("branch", card_id, card.pins[index].key)
    top = data_top(card, box)
    rows = layout.rows.get(card_id, ())
    if not math.isfinite(y - top):
        return Hit("card", card_id)
    row_top = top
    row = None
    for candidate in rows:
        height = row_height(candidate)
        if row_top <= y < row_top + height:
            row = candidate
            break
        row_top += height
    if row is not None:
        half = box.x + box.w / 2
        port = row.input if x < half else row.output
        if port is not None:
            return Hit("port", card_id, port.key, port)
    return Hit("card", card_id)
