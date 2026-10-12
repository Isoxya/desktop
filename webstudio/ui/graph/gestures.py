# -*- coding: utf-8 -*-
"""Dragging cards, groups and selection rectangles on the graph canvas."""

import math

from webstudio.graph import edit
from webstudio.graph.layout import Box

CLICK_SLOP = 4


class GraphGestures:
    """Moving cards, including a whole selected group."""

    def _begin_move(self, card_id):
        """Pick up one card, or the whole selected group."""
        selected = {item for item in self.selection
                    if item in self.level.cards
                    and self.level.cards[item].movable}
        if card_id not in selected:
            selected = {card_id}
            self.state.selected = card_id
            self.selection = {card_id}
            self.invalidate_selection()
        ordered = tuple(item for item in self.layout.order if item in selected)
        self._moving_cards = ordered or (card_id,)
        self._move_boxes = {
            item: Box(box.x, box.y, box.w, box.h)
            for item in self._moving_cards
            if (box := self.layout.boxes.get(item)) is not None}
        if len(self._moving_cards) == 1:
            self._move_box = self._move_boxes.get(self._moving_cards[0])
            self.overlay.moving = self._moving_cards[0]
            self.overlay.moving_cards = ()
        else:
            self._move_box = self._move_boxes.get(self._moving_cards[0])
            self.overlay.moving = ""
            self.overlay.moving_cards = self._moving_cards

    def freeze_layout(self):
        """Pin every card where it is now, before an order-changing edit.

        Popping an action out removes it from the packed sequence.  Without
        saved positions the other cards reflow and jump; Auto Arrange is the
        only action that should make that happen.
        """
        if self.level is None or self.layout is None:
            return False
        boxes = {
            card_id: (box.x, box.y)
            for card_id, box in self.layout.boxes.items()
            if (card := self.level.cards.get(card_id)) is not None
            and (card.kind in ("variable", "start", "end")
                 or card.action is not None)
        }
        boxes.update(getattr(self.layout, "tokens", {}))
        return self._try(edit.freeze_layout, boxes) is not None

    def _pop_out(self, card):
        """Take an action out of the execution order but keep its card."""
        from webstudio.actions.tree import ensure_action_ids
        from webstudio.command_engine.engine import carry_out

        if not hasattr(card, "action"):
            card = self.level.cards.get(card) \
                if self.level is not None else None
        action = card.action if card is not None else None
        if not isinstance(action, dict):
            return
        ensure_action_ids(self.target.actions)
        action_id = str(action.get("id") or "")
        if not action_id:
            return
        # Keep the arrangement the user was looking at.  The popped card may
        # keep its place beside the flow, and the cards around it must not
        # reflow merely because one action left the sequence.
        freeze = getattr(self, "freeze_layout", None)
        if callable(freeze):
            freeze()
        self._try(carry_out, f"actions\\pop\\{action_id}")
        self.refresh()

    # -- moving a card or a transient circle ------------------------------------- #
    def _begin_token_move(self, token_id):
        """Pick up one transient-value circle; it has its own place."""
        self._moving_token = token_id
        self.overlay.moving_token = token_id
        self.overlay.moving_token_offset = (0.0, 0.0)

    def _drag_token(self, dx, dy):
        if not self._moved and math.hypot(dx, dy) <= CLICK_SLOP:
            return
        self._moved = True
        self.overlay.moving_token_offset = (dx / self.scale,
                                            dy / self.scale)
        self.area.queue_draw()

    def _drop_token(self):
        token_id = self.overlay.moving_token or self._moving_token
        shift_x, shift_y = self.overlay.moving_token_offset
        self.overlay.moving_token = ""
        self.overlay.moving_token_offset = (0.0, 0.0)
        self._moving_token = ""
        point = self.layout.tokens.get(token_id) \
            if self.layout is not None else None
        if point is None:
            self._rebuild_current()
            return
        self._try(edit.set_token_position, token_id,
                  point[0] + shift_x, point[1] + shift_y)
        self._rebuild_current()

    def _drag_card(self, dx, dy):
        if not self._moved and math.hypot(dx, dy) <= CLICK_SLOP:
            return
        self._moved = True
        self.overlay.moving_offset = (dx / self.scale, dy / self.scale)
        if len(self._moving_cards) > 1:
            self.overlay.moving = ""
            self.overlay.moving_cards = self._moving_cards
        else:
            card_id = self._press.card if self._press is not None \
                else self._moving_cards[0]
            self.overlay.moving = card_id
            self.overlay.moving_cards = ()
        self.area.queue_draw()

    def _drag_marquee(self, dx, dy):
        if self._marquee is None:
            return
        self._moved = self._moved or math.hypot(dx, dy) > CLICK_SLOP
        x, y = self.to_graph(self._press_pos[0] + dx,
                             self._press_pos[1] + dy)
        self.overlay.marquee = (self._marquee[0], self._marquee[1], x, y)
        self.area.queue_draw()

    def _finish_marquee(self):
        """Select every movable card the rubber band touched."""
        rect = self.overlay.marquee
        self.overlay.marquee = None
        if rect is None:
            return
        x1, y1, x2, y2 = rect
        area = Box(min(x1, x2), min(y1, y2),
                   abs(x2 - x1), abs(y2 - y1))
        picked = []
        for card_id in self.layout.order:
            card = self.level.cards.get(card_id)
            box = self.layout.boxes.get(card_id)
            if card is not None and box is not None and card.movable \
                    and box.intersects(area):
                picked.append(card_id)
        if self._extend:
            self.selection.update(picked)
        else:
            self.selection = set(picked)
        self.state.selected = picked[-1] if picked else ""
        self.invalidate_selection()

    def _drop_card(self):
        card_id = self.overlay.moving
        shift_x, shift_y = self.overlay.moving_offset
        self.overlay.moving = ""
        self.overlay.moving_cards = ()
        self.overlay.moving_offset = (0.0, 0.0)
        self._moving_cards = ()
        self._move_boxes = {}
        self._backdrop = self._backdrop_key = None
        box = self.layout.boxes.get(card_id)
        if box is not None:
            box = Box(box.x + shift_x, box.y + shift_y, box.w, box.h)
        card = self.level.cards.get(card_id)
        if box is None or card is None or not card.movable:
            self._rebuild_current()
            return
        if card.kind == "variable":
            operation = edit.set_variable_card_position
        elif card.action is not None or card.kind in ("start", "end"):
            operation = edit.set_position
        else:
            self._rebuild_current()
            return
        if self._try(operation, card_id, box.x, box.y) is None:
            self._rebuild_current()
        else:
            # Positions are excluded from the action render-state diff, so
            # the view is not invalidated for a move.  Rebuild here or the
            # card falls back to its pre-drag place.
            self._rebuild_current()

    def _drop_cards(self):
        """Save the new places of an entire dragged selection."""
        card_ids = tuple(self.overlay.moving_cards or ())
        shift_x, shift_y = self.overlay.moving_offset
        self.overlay.moving_cards = ()
        self.overlay.moving_offset = (0.0, 0.0)
        self._moving_cards = ()
        self._move_boxes = {}
        self._backdrop = self._backdrop_key = None
        if not card_ids:
            return
        for card_id in card_ids:
            card = self.level.cards.get(card_id)
            box = self.layout.boxes.get(card_id)
            if card is None or box is None or not card.movable:
                continue
            x = box.x + shift_x
            y = box.y + shift_y
            if card.kind == "variable":
                operation = edit.set_variable_card_position
            elif card.action is not None or card.kind in ("start", "end"):
                operation = edit.set_position
            else:
                continue
            self._try(operation, card_id, x, y)
        self._rebuild_current()

