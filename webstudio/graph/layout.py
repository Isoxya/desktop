# -*- coding: utf-8 -*-
"""Where each card of a level goes, and where its wires attach.

Actions run left to right.  A card that has been dragged somewhere keeps its
place (``graph_pos`` on its action); every other card is placed
automatically: a long list wraps onto further rows like text, and the paths
of an If are stacked beside it.  All numbers are in graph units; the view
scales them.
"""

from dataclasses import dataclass, field

from webstudio.graph.level import INPUTS, OUTPUTS, SOURCE, START

CARD_W = 250
TITLE_H = 30
SUBTITLE_H = 18
ROW_H = 22
CARD_PAD = 8
H_GAP = 64
V_GAP = 44
LANE_GAP = 20
MARGIN = 24
TOP = 40
WRAP_WIDTH = 1900
INDENT = 14
START_W = 96
START_H = 34
PIN_HIT = 11
OPEN_W = 54
OPEN_H = 20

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

    def anchor(self, card_id, key):
        return self.anchors.get((card_id, key))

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
        written = [p for p in card.inputs if p.root == root]
        shown = []
        for port in card.outputs:
            if port.root == root:
                shown.append((port, 0))
                shown.extend((child, 1) for child in port.children)
        for index in range(max(len(written), len(shown))):
            row = Row(input=written[index] if index < len(written) else None)
            if index < len(shown):
                row.output, row.indent = shown[index]
            rows.append(row)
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
    if card.kind == "source":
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


def card_size(card):
    if card.kind == "start":
        return START_W, START_H
    height = header_height(card) + branch_rows(card) * ROW_H
    rows = len(card_rows(card)) + (1 if card.notes else 0)
    if rows:
        height += rows * ROW_H + CARD_PAD
    else:
        height += 4
    return CARD_W, height


def open_rect(box):
    """The Open button of a block, at the right of its title."""
    return Box(box.right - 12 - OPEN_W, box.y + (TITLE_H - OPEN_H) / 2,
               OPEN_W, OPEN_H)


def data_top(card, box):
    return box.y + header_height(card) + branch_rows(card) * ROW_H


def stored_position(card):
    action = card.action
    value = action.get("graph_pos") if isinstance(action, dict) else None
    if (isinstance(value, (list, tuple)) and len(value) == 2
            and all(isinstance(part, (int, float))
                    and not isinstance(part, bool) for part in value)):
        return float(value[0]), float(value[1])
    return None


class _Placer:
    def __init__(self, wrap_width):
        self.wrap_width = wrap_width
        self.sizes = {}
        self.boxes = {}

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

    def place_list(self, units, x0, y0, wrap):
        x, y = x0, y0
        row_h = 0.0
        for unit in units:
            w, h = self.measure(unit)
            if x > x0 and (x - x0) + w > wrap:
                x = x0
                y += row_h + V_GAP
                row_h = 0.0
            self.place(unit, x, y)
            x += w + H_GAP
            row_h = max(row_h, h)
        return y + row_h

    def place(self, unit, x, y):
        card = unit.card
        width, height = card_size(card)
        self.boxes[card.id] = Box(x, y, width, height)
        lane_x = x + width + H_GAP
        lane_y = y
        for _pin, inner in unit.branches:
            if not inner:
                continue
            bottom = self.place_list(inner, lane_x, lane_y, 10 ** 9)
            lane_y = bottom + LANE_GAP


def layout_level(level, wrap_width=WRAP_WIDTH):
    """Place every card of ``level``."""
    layout = Layout()
    placer = _Placer(wrap_width)
    cards = level.cards
    start = cards[START]

    side = [start]
    for card_id in (INPUTS, SOURCE):
        if card_id in cards:
            side.append(cards[card_id])
    y = TOP
    for card in side:
        width, height = card_size(card)
        placer.boxes[card.id] = Box(MARGIN, y, width, height)
        y += height + V_GAP
    column = max(card_size(card)[0] for card in side)
    x0 = MARGIN + column + H_GAP

    bottom = placer.place_list(level.units, x0, TOP, wrap_width)
    reach = max([box.right for box in placer.boxes.values()] + [x0])
    if OUTPUTS in cards:
        width, height = card_size(cards[OUTPUTS])
        placer.boxes[OUTPUTS] = Box(reach + H_GAP, TOP, width, height)

    order = [START]
    order += [card_id for card_id in (INPUTS, SOURCE) if card_id in cards]
    order += [unit.card.id for unit in level.all_units()]
    if OUTPUTS in cards:
        order.append(OUTPUTS)
    layout.order = order

    for card_id in order:
        card = cards[card_id]
        box = placer.boxes[card_id]
        saved = stored_position(card)
        if saved is not None:
            box = Box(saved[0], saved[1], box.w, box.h)
        layout.boxes[card_id] = box
        anchor_card(layout, card, box)

    right = max(box.right for box in layout.boxes.values())
    low = max(box.bottom for box in layout.boxes.values())
    layout.width = max(right, MARGIN) + MARGIN
    layout.height = max(low, bottom, MARGIN) + MARGIN
    return layout


def anchor_card(layout, card, box):
    layout.rows[card.id] = rows = card_rows(card)
    top = data_top(card, box)
    for index, row in enumerate(rows):
        center = top + index * ROW_H + ROW_H / 2
        if row.input is not None:
            layout.anchors[(card.id, row.input.key)] = (box.x, center)
        if row.output is not None:
            layout.anchors[(card.id, row.output.key)] = (box.right, center)
        if row.field is not None:
            # Every variable a setting reads or fills meets it at its row.
            for port in row.field.in_ports:
                layout.anchors[(card.id, port.key)] = (box.x, center)
            for port in row.field.out_ports:
                layout.anchors[(card.id, port.key)] = (box.right, center)
    middle = box.y + (box.h / 2 if card.kind == "start" else TITLE_H / 2)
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

    kind: str                   # card | open | flow_in | pin | port | branch
    card: str
    key: object = None
    port: object = None
    # On the pin itself, rather than on the line of the port.
    near: bool = False


def _near(point, x, y):
    return point is not None and (
        (point[0] - x) ** 2 + (point[1] - y) ** 2 <= PIN_HIT ** 2)


def hit_test(level, layout, x, y):
    """The part of a card under ``(x, y)``, or ``None``."""
    card_id = layout.card_at(x, y, slack=PIN_HIT)
    if card_id is None:
        return None
    card = level.cards[card_id]
    box = layout.boxes[card_id]
    if _near(layout.anchor(card_id, FLOW_IN), x, y) and card.flows:
        return Hit("flow_in", card_id)
    for pin in card.pins:
        point = layout.anchor(card_id, pin_anchor_key(pin.key))
        if _near(point, x, y):
            return Hit("pin", card_id, pin.key, near=True)
    for row in layout.rows.get(card_id, ()):
        for port in (row.input, row.output):
            if port is not None and _near(
                    layout.anchor(card_id, port.key), x, y):
                return Hit("port", card_id, port.key, port, near=True)
    if not box.contains(x, y):
        return None
    if card.openable and open_rect(box).contains(x, y):
        return Hit("open", card_id)
    if card.kind == "branch":
        base = box.y + header_height(card)
        index = int((y - base) // ROW_H)
        if 0 <= index < len(card.pins) and y >= base:
            return Hit("branch", card_id, card.pins[index].key)
    top = data_top(card, box)
    rows = layout.rows.get(card_id, ())
    index = int((y - top) // ROW_H)
    if y >= top and 0 <= index < len(rows):
        row = rows[index]
        half = box.x + box.w / 2
        port = row.input if x < half else row.output
        if port is not None:
            return Hit("port", card_id, port.key, port)
    return Hit("card", card_id)
