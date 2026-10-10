# -*- coding: utf-8 -*-
"""Pointer, keyboard and menus of the Graph view.

* Dragging empty space (or the middle button) moves the picture.
* Dragging a card moves it; where it was put is remembered.
* Dragging from a triangle pin wires the sequence: the card you drop on runs
  next.  Dropping on empty space asks which action to add there.
* Dragging from a variable pin wires a value: the action it lands on reads
  that variable instead.
"""

import math

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, GLib, Gtk

from webstudio.actions.registry import get_spec
from webstudio.graph import edit
from webstudio.graph.edit import GraphEditError
from webstudio.graph.layout import (
    FLOW_IN, Box, anchor_card, pin_anchor_key,
)
from webstudio.graph.level import NEXT, START
from webstudio.graph.model import IN, OUT
from webstudio.graph.motion import pan_distance, zoom_factor
from webstudio.graph.rewire import fillable_params

CLICK_SLOP = 4
SCROLL_STEP = 48


def _standing_in(card):
    """Whether a card only stands for variables that live elsewhere."""
    return card.kind in ("source", "inputs", "outputs")


def _tidy(items):
    """A menu without separators at its ends or two in a row."""
    result = []
    for item in items:
        if item[0] is None and (not result or result[-1][0] is None):
            continue
        result.append(item)
    while result and result[-1][0] is None:
        result.pop()
    return result


class GraphInput:
    """The editing half of :class:`~webstudio.ui.graph.view.GraphView`."""

    def _wire_input(self):
        self._mode = None
        self._press = None
        self._press_pos = (0.0, 0.0)
        self._moved = False
        self._extend = False
        self._origin = (0.0, 0.0)
        self._move_box = None
        self._source = None
        self._popover = None

        drag = Gtk.GestureDrag()
        drag.set_button(1)
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        self.area.add_controller(drag)

        pan = Gtk.GestureDrag()
        pan.set_button(2)
        pan.connect("drag-begin", self._on_pan_begin)
        pan.connect("drag-update", self._on_pan_update)
        self.area.add_controller(pan)

        click = Gtk.GestureClick()
        click.set_button(1)
        click.connect("pressed", self._on_pressed)
        self.area.add_controller(click)

        context = Gtk.GestureClick()
        context.set_button(3)
        context.connect("pressed", self._on_context)
        self.area.add_controller(context)

        scroll = Gtk.EventControllerScroll.new(
            Gtk.EventControllerScrollFlags.BOTH_AXES)
        scroll.connect("scroll", self._on_scroll)
        self.area.add_controller(scroll)

        zoom = Gtk.GestureZoom()
        zoom.connect("scale-changed", self._on_pinch)
        zoom.connect("begin", lambda *_a: setattr(
            self, "_pinch_base", self.scale))
        self.area.add_controller(zoom)

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_motion)
        motion.connect("leave", lambda *_a: self._set_hover(None))
        self.area.add_controller(motion)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.area.add_controller(keys)

    # -- messages ------------------------------------------------------------ #
    def _toast(self, message):
        overlay = getattr(self.host, "toast_overlay", None)
        if overlay is not None:
            overlay.add_toast(Adw.Toast.new(str(message)))

    def _try(self, operation, *args, **kwargs):
        """Run an edit; say why when it is refused."""
        try:
            return operation(self.target, *args, **kwargs)
        except GraphEditError as exc:
            self._toast(exc)
        return None

    # -- the pointer ------------------------------------------------------------ #
    def _on_drag_begin(self, gesture, x, y):
        self._close_popover()
        self.area.grab_focus()
        state = (gesture.get_current_event_state()
                 if gesture is not None else Gdk.ModifierType(0))
        self._extend = bool(state & Gdk.ModifierType.CONTROL_MASK)
        hit = self.hit_at(x, y)
        self._press = hit
        self._press_pos = (x, y)
        self._origin = (self.tx, self.ty)
        self._moved = False
        self._mode = "pan"
        if hit is None:
            return
        card = self.level.cards[hit.card]
        if hit.kind in ("pin", "flow_in") or (
                hit.kind == "port" and hit.near):
            self._begin_wire(hit)
        elif hit.kind == "open":
            self._mode = "open"
        elif hit.kind in ("card", "branch", "port") and card.movable:
            self._mode = "move"
            self._move_box = self.layout.boxes[hit.card]

    def _begin_wire(self, hit):
        card = self.level.cards[hit.card]
        if hit.kind == "pin":
            source = {"kind": "flow", "side": OUT, "card": hit.card,
                      "pin": hit.key}
        elif hit.kind == "flow_in":
            source = {"kind": "flow", "side": IN, "card": hit.card}
        else:
            source = {"kind": "var", "side": hit.port.side,
                      "card": hit.card, "port": hit.port}
        if source["kind"] == "flow" and card.kind == "start" \
                and source["side"] == IN:
            return
        self._source = source
        self._mode = "wire"

    def _on_drag_update(self, _gesture, dx, dy):
        mode = self._mode
        if mode == "pan":
            self.tx = self._origin[0] + dx
            self.ty = self._origin[1] + dy
            self._moved = self._moved or math.hypot(dx, dy) > CLICK_SLOP
            self.area.queue_draw()
        elif mode == "move":
            self._drag_card(dx, dy)
        elif mode == "wire":
            self._drag_wire(dx, dy)
        elif mode == "open":
            self._moved = self._moved or math.hypot(dx, dy) > CLICK_SLOP

    def _on_drag_end(self, _gesture, dx, dy):
        mode, self._mode = self._mode, None
        moved = self._moved or math.hypot(dx, dy) > CLICK_SLOP
        if mode == "move" and moved:
            self._drop_card()
        elif mode == "wire" and moved:
            self._drop_wire(dx, dy)
        elif mode == "open" and not moved:
            if self._press is not None:
                self.open_card(self._press.card)
        elif not moved:
            self._click(self._press)
        if mode == "wire":
            self.overlay.wire = None
            self._source = None
            self.area.queue_draw()

    def _on_pan_begin(self, _gesture, _x, _y):
        self._pan_origin = (self.tx, self.ty)

    def _on_pan_update(self, _gesture, dx, dy):
        self.tx = self._pan_origin[0] + dx
        self.ty = self._pan_origin[1] + dy
        self.area.queue_draw()

    def _click(self, hit):
        if hit is not None and hit.kind == "port" and not hit.near:
            card = self.level.cards[hit.card]
            port = hit.port
            if card.kind in ("source", "inputs", "outputs") \
                    and port.parent is None and (port.parts or port.expanded):
                self.toggle_variable(port.root)
                return
        card_id = hit.card if hit is not None else ""
        if getattr(self, "_extend", False) and card_id \
                and self.level.cards[card_id].movable:
            # Ctrl+click adds a card to the ones picked, or takes it out.
            if self.state.selected:
                self.selection.add(self.state.selected)
            if card_id in self.selection:
                self.selection.discard(card_id)
            else:
                self.selection.add(card_id)
            self.state.selected = card_id if card_id in self.selection \
                else next(iter(self.selection), "")
            self._content_changed()
            return
        self.state.selected = card_id
        self.selection = {card_id} if card_id else set()
        self._content_changed()
        card = self.level.cards.get(card_id)
        if card is not None and card.action is not None:
            self.host.last_focused_action = card.action

    def _on_pressed(self, _gesture, presses, x, y):
        if presses != 2:
            return
        hit = self.hit_at(x, y)
        if hit is not None and hit.kind in ("card", "branch", "port"):
            self.edit_card(hit.card, hit.key if hit.kind == "branch" else "")

    def _on_scroll(self, controller, dx, dy):
        wheel = controller.get_unit() == Gdk.ScrollUnit.WHEEL
        state = controller.get_current_event_state()
        if state & Gdk.ModifierType.CONTROL_MASK:
            self.zoom_by(zoom_factor(dy, wheel), self._pointer)
            return True
        self.tx -= pan_distance(dx, wheel)
        self.ty -= pan_distance(dy, wheel)
        self.area.queue_draw()
        return True

    def _on_pinch(self, _gesture, scale):
        base = getattr(self, "_pinch_base", self.scale)
        self.zoom_by(max(0.08, min(3.0, base * scale)) / self.scale,
                     self._pointer)

    def _on_motion(self, _controller, x, y):
        self._pointer = (x, y)
        if self._mode is None:
            self._set_hover(self.hit_at(x, y))

    def _set_hover(self, hit):
        old = self.overlay.hover
        if hit == old:
            return
        self.overlay.hover = hit
        self.area.queue_draw()

    # -- moving a card ------------------------------------------------------------- #
    def _drag_card(self, dx, dy):
        if not self._moved and math.hypot(dx, dy) <= CLICK_SLOP:
            return
        self._moved = True
        card_id = self._press.card
        self.overlay.moving = card_id
        origin = self._move_box
        box = Box(origin.x + dx / self.scale, origin.y + dy / self.scale,
                  origin.w, origin.h)
        self.layout.boxes[card_id] = box
        anchor_card(self.layout, self.level.cards[card_id], box)
        self.area.queue_draw()

    def _drop_card(self):
        card_id = self.overlay.moving
        self.overlay.moving = ""
        self._backdrop = self._backdrop_key = None
        box = self.layout.boxes.get(card_id)
        card = self.level.cards.get(card_id)
        if box is None or card is None or card.action is None:
            self._build_level()
            return
        if self._try(edit.set_position, card_id, box.x, box.y) is None:
            self._build_level()
        else:
            self._content_changed()

    # -- wiring --------------------------------------------------------------------- #
    def _source_point(self):
        source = self._source
        if source["kind"] == "flow":
            if source["side"] == OUT:
                return self.layout.anchor(
                    source["card"], pin_anchor_key(source["pin"]))
            return self.layout.anchor(source["card"], FLOW_IN)
        return self.layout.anchor(source["card"], source["port"].key)

    def _drag_wire(self, dx, dy):
        x = self._press_pos[0] + dx
        y = self._press_pos[1] + dy
        start = self._source_point()
        if start is None:
            return
        self._moved = True
        hit = self.hit_at(x, y)
        target = hit if self._target_ok(hit) else None
        source = self._source
        color = "flow" if source["kind"] == "flow" else source["port"].root
        self.overlay.wire = (start, self.to_graph(x, y), color, target)
        self.area.queue_draw()

    def _target_ok(self, hit):
        """Whether dropping the wire on ``hit`` would connect something."""
        if hit is None or hit.card == self._source["card"]:
            return False
        card = self.level.cards[hit.card]
        source = self._source
        if source["kind"] == "flow":
            if source["side"] == OUT:
                return card.flows
            return hit.kind == "pin" or (
                hit.kind == "card" and len(card.pins) == 1
                and card.kind != "branch")
        port = source["port"]
        if hit.kind == "port":
            if hit.port.side == port.side:
                return False
            # A project variable, the inputs of a block and its outputs are
            # not actions: a wire between two of them says nothing.
            return not (_standing_in(self.level.cards[source["card"]])
                        and _standing_in(card))
        return (hit.kind == "card" and port.side == OUT
                and bool(self._fillable(card)))

    def _fillable(self, card):
        if card.kind not in ("action", "block") or card.action is None:
            return []
        return fillable_params(get_spec(card.node.name))

    def _drop_wire(self, dx, dy):
        x = self._press_pos[0] + dx
        y = self._press_pos[1] + dy
        source = self._source
        hit = self.hit_at(x, y)
        container = self.current_container()
        if source["kind"] == "flow":
            self._drop_flow(source, hit, x, y, container)
        elif self._target_ok(hit):
            self._drop_variable(source, hit, x, y)

    def _drop_flow(self, source, hit, x, y, container):
        if hit is None:
            if source["side"] == OUT:
                self._add_after_pin(source["card"], source["pin"],
                                    self.to_graph(x, y))
            return
        if not self._target_ok(hit):
            return
        if source["side"] == OUT:
            self._try(edit.connect_flow, source["card"], source["pin"],
                      hit.card, container)
            return
        card = self.level.cards[hit.card]
        pin = hit.key if hit.kind == "pin" else card.pins[0].key
        self._try(edit.connect_flow, hit.card, pin, source["card"],
                  container)

    def _drop_variable(self, source, hit, x, y):
        port = source["port"]
        if hit.kind == "port":
            out_card, out_port = ((source["card"], port) if port.side == OUT
                                  else (hit.card, hit.port))
            in_card, in_port = ((hit.card, hit.port) if port.side == OUT
                                else (source["card"], port))
            if out_port.stub:
                # A result setting with no variable yet: it can save into a
                # variable of the project, which is a name to give it.
                if _standing_in(self.level.cards[in_card]):
                    self._try(edit.fill_output, out_port.owner,
                              out_port.field, in_port.root, in_port.path)
                else:
                    self._toast("Give that result a variable first, or drop "
                                "it on a variable of the project.")
                return
            if in_port.stub:
                self._try(edit.fill_input, in_port.owner, in_port.field,
                          out_port.root, out_port.path)
                return
            if _standing_in(self.level.cards[in_card]):
                # Into a variable: the action saves its result there.
                self._try(edit.set_output, out_port.owner, out_port,
                          in_port.root, in_port.path)
                return
            self._try(edit.set_input, in_port.owner, in_port,
                      out_port.root, out_port.path)
            return
        card = self.level.cards[hit.card]
        params = self._fillable(card)
        if len(params) == 1:
            self._fill(card, params[0], port)
            return
        self._popup([(f"Use as {param.label}",
                      lambda p=param: self._fill(card, p, port))
                     for param in params], x, y)

    def _fill(self, card, param, port):
        self._try(edit.fill_input, card.id, param.key, port.root, port.path)

    # -- adding ---------------------------------------------------------------------- #
    def add_here(self, position=None):
        """Add an action at the end of what is shown."""
        try:
            items = edit.container_list(self.target, self.current_container())
        except GraphEditError as exc:
            self._toast(exc)
            return
        self._add(items, len(items), position)

    def _add_after_pin(self, card_id, pin, position):
        try:
            if card_id == START:
                items = edit.container_list(
                    self.target, self.current_container())
                index = 0
            elif pin == NEXT:
                items, index = edit.insertion_after(self.target, card_id)
            else:
                items, index = edit.insertion_in_branch(
                    self.target, card_id, pin)
        except GraphEditError as exc:
            self._toast(exc)
            return
        self._add(items, index, position)

    def _add(self, items, index, position=None):
        from webstudio.actions.ui.action_dialogs import AddActionDialog

        host = self.host
        if getattr(host, "is_running", False):
            return
        refuse = getattr(host, "refuse_edit", None)
        if callable(refuse) and refuse():
            return
        host.active_parent_list = items
        host.active_insert_index = max(0, min(int(index), len(items)))
        host.action_added_hook = None if position is None else (
            lambda action: self._place_new(action, position))
        dialog = AddActionDialog(parent=host, on_action_selected=lambda: None)
        dialog.connect("close-request", self._add_closed)
        dialog.present()

    def _add_closed(self, *_args):
        self.host.action_added_hook = None
        return False

    def _place_new(self, action, position):
        action_id = action.get("id")
        if action_id:
            edit.set_position(self.target, action_id,
                              position[0] - 125, position[1] - 15,
                              undo=False)
            self.state.selected = str(action_id)

    # -- editing ---------------------------------------------------------------------- #
    def edit_card(self, card_id, pin=""):
        card = self.level.cards.get(card_id)
        if card is None or not card.editable or card.action is None:
            return
        action = card.action
        if pin:
            for member in card.members:
                if member.id == pin:
                    action = member.action
        self.host.last_focused_action = action
        self.host.open_edit_dialog(action)

    def delete_selected(self):
        card = self.level.cards.get(self.state.selected) \
            if self.level is not None else None
        if card is None or not card.movable or card.action is None:
            return
        self.state.selected = ""
        self._try(edit.delete_card, card.id)

    def arrange(self):
        """Forget where cards were put on this canvas."""
        if self.level is None:
            return
        ids = [card.id for card in self.level.cards.values()
               if card.action is not None]
        count = self._try(edit.clear_positions, ids)
        if count == 0:
            self._toast("The cards are already arranged automatically.")

    # -- menus ------------------------------------------------------------------------- #
    def _close_popover(self):
        popover, self._popover = self._popover, None
        if popover is not None:
            popover.popdown()

    def _popup(self, items, x, y):
        """A small menu at a point of the canvas: ``[(label, callback)]``."""
        if not items:
            return
        self._close_popover()
        popover = Gtk.Popover()
        popover.set_parent(self.area)
        popover.set_has_arrow(False)
        popover.set_position(Gtk.PositionType.BOTTOM)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        popover.set_pointing_to(rect)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_margin_top(4)
        box.set_margin_bottom(4)
        box.set_margin_start(4)
        box.set_margin_end(4)
        for label, callback in items:
            if label is None:
                box.append(Gtk.Separator())
                continue
            button = Gtk.Button(label=label)
            button.add_css_class("flat")
            button.get_child().set_halign(Gtk.Align.START)
            button.connect("clicked", self._menu_chosen, popover, callback)
            box.append(button)
        popover.set_child(box)
        popover.connect("closed", lambda p: GLib.idle_add(p.unparent))
        self._popover = popover
        popover.popup()

    def _menu_chosen(self, _button, popover, callback):
        self._popover = None
        popover.popdown()

        def run():
            callback()
            return False

        GLib.idle_add(run)

    def _on_context(self, _gesture, _presses, x, y):
        self.area.grab_focus()
        hit = self.hit_at(x, y)
        position = self.to_graph(x, y)
        if hit is None:
            items = [("Add Action Here…",
                      lambda: self.add_here(position)),
                     ("Arrange Cards Automatically", self.arrange),
                     ("Fit Everything", self.fit)]
            subflows = self.canvas_subflow_items()
            if subflows:
                items += [(None, None)] + subflows
            self._popup(_tidy(items), x, y)
            return
        card = self.level.cards[hit.card]
        if card.id not in self.selection:
            self.selection = {card.id}
        self.state.selected = card.id
        self._content_changed()
        self._popup(self._card_menu(card, position), x, y)

    def _card_menu(self, card, position):
        items = []
        if card.editable and card.action is not None:
            items.append(("Edit…", lambda: self.edit_card(card.id)))
        if card.openable:
            items.append(("Open", lambda: self.open_card(card.id)))
        if card.kind == "branch":
            roles = [member.role for member in card.members]
            items.append((None, None))
            items.append(("Add Else If", lambda: self._add_branch(
                card.id, "else_if")))
            if "else" not in roles:
                items.append(("Add Else", lambda: self._add_branch(
                    card.id, "else")))
        if card.flows:
            items.append((None, None))
            items.append(("Add Action After…",
                          lambda: self._add_after_pin(
                              card.id, NEXT, position)))
        extra = self.call_menu_items(card) + self.extract_menu_items(card)
        if extra:
            items.append((None, None))
            items.extend(extra)
        if card.movable and card.action is not None:
            items.append((None, None))
            items.append(("Delete", self.delete_selected))
        return _tidy(items)

    def _add_branch(self, card_id, role):
        made = self._try(edit.add_branch, card_id, role)
        if made is None:
            return
        if role == "else":
            self._toast("Added an Else")
        else:
            # An Else If needs its condition.
            GLib.idle_add(lambda: self.host.open_edit_dialog(made) and False)

    # -- keys -------------------------------------------------------------------------- #
    def _on_key(self, _controller, keyval, _keycode, state):
        control = state & Gdk.ModifierType.CONTROL_MASK
        alt = state & Gdk.ModifierType.ALT_MASK
        if alt:
            if keyval == Gdk.KEY_Left or keyval == Gdk.KEY_Up:
                self.go_up()
                return True
            return False
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            card = self.level.cards.get(self.state.selected) \
                if self.level is not None else None
            if card is None:
                return False
            if control and card.openable:
                self.open_card(card.id)
            else:
                self.edit_card(card.id)
            return True
        if control:
            return False
        if keyval in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete):
            self.delete_selected()
            return True
        if keyval == Gdk.KEY_BackSpace:
            self.go_up()
            return True
        if keyval in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
            self.zoom_by(1.25)
        elif keyval in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
            self.zoom_by(1 / 1.25)
        elif keyval in (Gdk.KEY_0, Gdk.KEY_KP_0, Gdk.KEY_Home):
            self.fit()
        elif keyval == Gdk.KEY_1:
            self.zoom_by(1.0 / self.scale)
        elif keyval == Gdk.KEY_Left:
            self.tx += SCROLL_STEP
        elif keyval == Gdk.KEY_Right:
            self.tx -= SCROLL_STEP
        elif keyval == Gdk.KEY_Up:
            self.ty += SCROLL_STEP
        elif keyval == Gdk.KEY_Down:
            self.ty -= SCROLL_STEP
        else:
            return False
        self.area.queue_draw()
        return True
