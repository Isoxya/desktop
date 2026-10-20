# -*- coding: utf-8 -*-
"""A uniform-grid index of one laid-out level.

The painter and prefetch ask for what is in a graph-space rectangle instead of
walking every card and edge for every tile.  Variable cards and transient tokens
are first-class entries.
"""

from dataclasses import dataclass, field

from webstudio.graph.layout import Box


@dataclass
class GraphIndex:
    cell: float = 512.0
    cells: dict = field(default_factory=dict)
    cards: dict = field(default_factory=dict)
    edges: dict = field(default_factory=dict)
    tokens: dict = field(default_factory=dict)
    order: list = field(default_factory=list)

    def _keys(self, box):
        x0 = int(box.x // self.cell)
        y0 = int(box.y // self.cell)
        x1 = int(box.right // self.cell)
        y1 = int(box.bottom // self.cell)
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                yield x, y

    def add(self, key, record, box):
        if box is None:
            return
        self.cards[key] = record if key not in self.cards else self.cards[key]
        if str(key).startswith("edge:"):
            self.edges[key] = record
        elif str(key).startswith("token:"):
            self.tokens[key] = record
        for cell in self._keys(box):
            self.cells.setdefault(cell, set()).add(key)

    def in_box(self, box):
        found = set()
        for cell in self._keys(box):
            found.update(self.cells.get(cell, ()))
        return [key for key in self.order if key in found]


def build_index(level, layout, cell=512.0):
    """Index the cards, visible edges and transient tokens of ``layout``."""
    index = GraphIndex(cell=cell)
    for card_id in layout.order:
        box = layout.boxes.get(card_id)
        if box is not None:
            index.add(card_id, level.cards.get(card_id), box)
    index.order = list(layout.order)
    for edgeno, edge in enumerate(level.data_edges):
        start = layout.anchor(edge.src, edge.src_key)
        end = layout.anchor(edge.dst, edge.dst_key)
        if start is None or end is None:
            continue
        box = Box(min(start[0], end[0]) - 16, min(start[1], end[1]) - 16,
                  abs(end[0] - start[0]) + 32,
                  abs(end[1] - start[1]) + 32)
        index.add(f"edge:{edgeno}", edge, box)
        index.order.append(f"edge:{edgeno}")
    for token_id, point in getattr(layout, "tokens", {}).items():
        box = Box(point[0] - 12, point[1] - 12, 24, 24)
        index.add(token_id, token_id, box)
        index.order.append(token_id)
    return index
