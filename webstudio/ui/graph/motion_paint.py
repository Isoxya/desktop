# -*- coding: utf-8 -*-
"""Live painting while cards or a transient circle are dragged."""

import math


class MotionPainter:
    """The dragged cards and the wire ends that follow them."""

    def paint_moving(self, cr, level, layout, view, state, card_id,
                     offset=(0.0, 0.0)):
        """The dragged card, with only its own wire ends following it."""
        cr.set_tolerance(0.8)
        self._moving_flow(cr, level, layout, view, card_id, offset)
        self._moving_data(cr, level, layout, card_id, offset)
        box = layout.boxes.get(card_id)
        if box is not None:
            cr.save()
            cr.translate(*offset)
            self._card(cr, level, level.cards[card_id], box, layout, state,
                       None)
            cr.restore()

    def paint_moving_cards(self, cr, level, layout, view, state, card_ids,
                           offset=(0.0, 0.0)):
        """Drag several cards as one, moving every attached wire end."""
        from webstudio.ui.graph.painter import (
            WIRE_WIDTH, _rgba, variable_color,
        )
        moving = set(card_ids)
        cr.set_tolerance(0.8)
        cr.set_line_width(WIRE_WIDTH)
        _rgba(cr, self.theme.flow, 1.0)
        for edge in level.flow_edges:
            if edge.src not in moving and edge.dst not in moving:
                continue
            placed = self.flow_path(cr, layout, edge)
            if placed is None:
                continue
            start, end, lane = placed
            start = self._moved_many(start, edge.src, moving, offset)
            end = self._moved_many(end, edge.dst, moving, offset)
            if self._visible(start, end, view):
                self._flow_wire(cr, start, end, lane)
                cr.stroke()
        for edge in level.data_edges:
            if edge.src not in moving and edge.dst not in moving:
                continue
            points = layout.data_wire(edge)
            if points is None:
                continue
            moved = (self._moved_many(points[0], edge.src, moving, offset),
                     *points[1:-1],
                     self._moved_many(points[-1], edge.dst, moving, offset))
            _rgba(cr, variable_color(edge.root, self.theme), 1.0)
            cr.set_line_width(WIRE_WIDTH)
            cr.set_dash([5, 4] if edge.carried else [])
            self._wire_path(cr, moved)
            cr.stroke()
            cr.set_dash([])
        for card_id in card_ids:
            box = layout.boxes.get(card_id)
            card = level.cards.get(card_id)
            if box is None or card is None:
                continue
            cr.save()
            cr.translate(*offset)
            self._card(cr, level, card, box, layout, state, None)
            cr.restore()

    def paint_moving_token(self, cr, level, layout, view, token_id,
                           offset=(0.0, 0.0)):
        """A transient circle being dragged, with its wires following it."""
        from webstudio.ui.graph.painter import (
            WIRE_WIDTH, _rgba, variable_color,
        )
        point = layout.tokens.get(token_id)
        token = next((item for item in getattr(level, "tokens", ())
                      if item.id == token_id), None)
        if point is None or token is None:
            return
        point = (point[0] + offset[0], point[1] + offset[1])
        if not all(math.isfinite(value) for value in point):
            return
        cr.set_tolerance(0.8)
        for edge in level.data_edges:
            if edge.root != token.root:
                continue
            points = layout.data_wire(edge)
            if points is None:
                continue
            moved = (points[0], point, points[-1])
            if not self._wire_visible(moved, view):
                continue
            _rgba(cr, variable_color(edge.root, self.theme), 1.0)
            cr.set_line_width(WIRE_WIDTH)
            cr.set_dash([5, 4] if edge.carried else [])
            self._wire_path(cr, moved)
            cr.stroke()
            cr.set_dash([])
        if view.contains(point[0], point[1], slack=16):
            self._token_circle(cr, point, token.root)

    @staticmethod
    def _moved_many(point, owner, moving, offset):
        if owner in moving and point is not None:
            return (point[0] + offset[0], point[1] + offset[1])
        return point

    @staticmethod
    def _moved_end(point, owner, card_id, offset):
        if owner == card_id and point is not None:
            return (point[0] + offset[0], point[1] + offset[1])
        return point

    def _moving_flow(self, cr, level, layout, view, card_id, offset):
        from webstudio.ui.graph.painter import WIRE_WIDTH, _rgba
        cr.set_line_width(WIRE_WIDTH)
        _rgba(cr, self.theme.flow, 1.0)
        for edge in level.flow_edges:
            if card_id not in (edge.src, edge.dst):
                continue
            placed = self.flow_path(cr, layout, edge)
            if placed is None:
                continue
            start, end, lane = placed
            start = self._moved_end(start, edge.src, card_id, offset)
            end = self._moved_end(end, edge.dst, card_id, offset)
            if not self._visible(start, end, view):
                continue
            self._flow_wire(cr, start, end, lane)
            cr.stroke()

    def _moving_data(self, cr, level, layout, card_id, offset):
        from webstudio.ui.graph.painter import (
            WIRE_WIDTH, _rgba, variable_color,
        )
        for edge in level.data_edges:
            if card_id not in (edge.src, edge.dst):
                continue
            points = layout.data_wire(edge)
            if points is None:
                continue
            moved = (self._moved_end(points[0], edge.src, card_id, offset),
                     *points[1:-1],
                     self._moved_end(points[-1], edge.dst, card_id, offset))
            _rgba(cr, variable_color(edge.root, self.theme), 1.0)
            cr.set_line_width(WIRE_WIDTH)
            cr.set_dash([5, 4] if edge.carried else [])
            self._wire_path(cr, moved)
            cr.stroke()
            cr.set_dash([])

