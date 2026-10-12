# -*- coding: utf-8 -*-
"""Pointer, keyboard and menus of the Graph view.

* Dragging empty space (or the middle button) moves the picture.
* Dragging a card moves it; where it was put is remembered.
* Dragging from a triangle pin wires the sequence: the card you drop on runs
  next.  Dropping on empty space asks which action to add there.
* Dragging from a variable pin wires a value: the action it lands on reads
  that variable instead.
"""

import logging
import math

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, GLib, Gtk

from webstudio.actions.registry import get_spec
from webstudio.command_engine.language import CommandError
from webstudio.graph import edit
from webstudio.graph.edit import GraphEditError
from webstudio.command_engine.engine import carry_out
from webstudio.graph import commands as graph_commands
from webstudio.graph.wiring import WiringError
from webstudio.graph.binding import can_connect
from webstudio.graph.layout import (
    FLOW_IN, Box, anchor_card, pin_anchor_key,
)
from webstudio.graph.level import NEXT, START
from webstudio.graph.model import IN, OUT, Port
from webstudio.graph.motion import pan_distance, zoom_factor
from webstudio.graph.rewire import fillable_params
from webstudio.ui.graph.gestures import CLICK_SLOP, GraphGestures

SCROLL_STEP = 48


def _standing_in(card):
    """Whether a card only stands for variables that live elsewhere."""
    return card.kind in ("source", "inputs", "outputs", "variable")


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


class GraphInput(GraphGestures):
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
        self._drag_anchor = None
        self.graph_tool = "select"
        self._moving_cards = ()
        self._moving_token = ""
        self._move_boxes = {}
        self._marquee = None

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
        drag.connect("cancel", self._cancel_gesture)
        self._drag_gesture = drag

    def _cancel_gesture(self, *_args):
        """Forget any gesture whose card or port may just have disappeared."""
        self._mode = None
        self._source = None
        self._press = None
        self._move_box = None
        self._moved = False
        self._extend = False
        self._drag_anchor = None
        self._moving_cards = ()
        self._moving_token = ""
        self._move_boxes = {}
        self._marquee = None
        overlay = getattr(self, "overlay", None)
        if overlay is not None:
            overlay.moving_offset = (0.0, 0.0)
            overlay.moving = ""
            overlay.moving_cards = ()
            overlay.moving_token = ""
            overlay.moving_token_offset = (0.0, 0.0)
            overlay.marquee = None
            overlay.wire = None
            overlay.hover = None
        # Do not close the popover here.  Showing a popover grabs the pointer,
        # which cancels the canvas drag; closing on that cancellation would
        # dismiss the menu before its button could handle the click.

    # -- messages ------------------------------------------------------------ #
    def _toast(self, message):
        overlay = getattr(self.host, "toast_overlay", None)
        if overlay is not None:
            overlay.add_toast(Adw.Toast.new(str(message)))

    def _try(self, operation, *args, **kwargs):
        """Run an edit; say why when it is refused."""
        try:
            return operation(self.target, *args, **kwargs)
        except (CommandError, GraphEditError, WiringError) as exc:
            self._toast(exc)
        except Exception as exc:
            logging.exception("Graph edit failed")
            self._toast(f"The change could not be made: {exc}")
        return None

    # -- the pointer ------------------------------------------------------------ #
    def _on_drag_begin(self, gesture, x, y):
        state = (gesture.get_current_event_state()
                 if gesture is not None else Gdk.ModifierType(0))
        self._extend = bool(
            state & (Gdk.ModifierType.CONTROL_MASK
                     | Gdk.ModifierType.SHIFT_MASK))
        hit = self.hit_at(x, y)
        if hit is None or hit.kind != "menu":
            self._close_popover()
        self.area.grab_focus()
        self._press = hit
        self._press_pos = (x, y)
        self._origin = (self.tx, self.ty)
        self._moved = False
        self._mode = "pan"
        if self.graph_tool == "pan":
            # The grab tool moves the view even when the drag starts on a
            # card.  Buttons that open on press still behave as clicks.
            if hit is not None and hit.kind in ("menu", "trash", "token"):
                self._mode = "click"
            return
        if hit is None:
            start = self.to_graph(x, y)
            self._marquee = start
            self.overlay.marquee = (start[0], start[1], start[0], start[1])
            self._mode = "marquee"
            return
        if hit.kind in ("menu", "trash"):
            # The menu opens on press and the trash button acts on release;
            # the drag must not move the card.
            self._mode = "click"
            return
        if hit.kind == "token":
            self._mode = "move_token"
            self._begin_token_move(hit.card)
            return
        card = self.level.cards.get(hit.card)
        if card is None:
            self._cancel_gesture()
            return
        if hit.kind in ("pin", "flow_in") or (
                hit.kind == "port" and hit.near):
            self._begin_wire(hit)
        elif hit.kind == "open":
            self._mode = "open"
        elif hit.kind in ("card", "branch", "port") and card.movable:
            self._mode = "move"
            self._begin_move(hit.card)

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
        elif mode == "move_token":
            self._drag_token(dx, dy)
        elif mode == "marquee":
            self._drag_marquee(dx, dy)
        elif mode == "wire":
            self._drag_wire(dx, dy)
        elif mode == "open":
            self._moved = self._moved or math.hypot(dx, dy) > CLICK_SLOP

    def _on_drag_end(self, _gesture, dx, dy):
        mode, self._mode = self._mode, None
        moved = self._moved or math.hypot(dx, dy) > CLICK_SLOP
        if mode == "move_token":
            if moved:
                self._drop_token()
            else:
                self._click(self._press)
            self.overlay.moving_token = ""
            self.overlay.moving_token_offset = (0.0, 0.0)
            self._moving_token = ""
        elif mode == "move" and moved:
            if self.overlay.moving_cards:
                self._drop_cards()
            else:
                self._drop_card()
        elif mode == "marquee":
            self._marquee = None
            if moved:
                self._finish_marquee()
            else:
                self.overlay.marquee = None
                self._click(self._press)
        elif mode == "wire" and moved:
            self._drop_wire(dx, dy)
        elif mode == "open" and not moved:
            if self._press is not None:
                self.open_card(self._press.card)
        elif not moved and self._press is not None \
                and self._press.kind == "trash":
            self._remove_variable_card(self._press.card)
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
        if hit is not None and hit.kind == "token":
            self._promote_transient_token(hit.card)
            return
        if hit is not None and hit.kind == "port" and not hit.near:
            card = self.level.cards[hit.card]
            port = hit.port
            if card.kind in ("source", "inputs", "outputs", "variable") \
                    and port.parent is None and (port.parts or port.expanded):
                self.toggle_variable(hit.card)
                return
        card_id = hit.card if hit is not None else ""
        if getattr(self, "_extend", False) and card_id \
                and self.level.cards[card_id].movable:
            # Ctrl+click or Shift+click adds a card to the ones picked,
            # or takes it out.
            if self.state.selected:
                self.selection.add(self.state.selected)
            if card_id in self.selection:
                self.selection.discard(card_id)
            else:
                self.selection.add(card_id)
            self.state.selected = card_id if card_id in self.selection \
                else next(iter(self.selection), "")
            self.invalidate_selection()
            return
        self.state.selected = card_id
        self.selection = {card_id} if card_id else set()
        card = self.level.cards.get(card_id)
        if card is not None and getattr(card, "variable", ""):
            self.selection = {
                other.id for other in self.level.cards.values()
                if getattr(other, "variable", "") == card.variable}
        self.invalidate_selection()
        if card is not None and card.action is not None:
            self.host.last_focused_action = card.action

    def _on_pressed(self, _gesture, presses, x, y):
        if presses == 1:
            hit = self.hit_at(x, y)
            if hit is not None and hit.kind == "menu":
                self._open_card_menu(hit.card, x, y)
            return
        hit = self.hit_at(x, y)
        if hit is not None and hit.kind == "wire":
            # The right-click menu is gone, so a double-click is the direct
            # way to remove a connection.
            self._remove_wire(hit.key)
            return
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

    # -- variable cards ------------------------------------------------------------ #
    def add_variable_card(self, name, x, y):
        """Create another view instance of ``name`` at a graph position."""
        from webstudio.graph import view_state as view_state_module

        state = getattr(self.host, "view_state", None)
        if not isinstance(state, dict):
            state = view_state_module.empty_document()
            self.host.view_state = state
        graph = state.setdefault("graph", {})
        cards = graph.setdefault("variable_cards", {})
        entries = cards.setdefault(str(self.current_container()), [])
        new_id = f"card_{name}_{len(entries) + 1}"
        while any(item.get("id") == new_id for item in entries):
            new_id += "_copy"
        entries.append({
            "id": new_id,
            "variable": str(name),
            "x": x,
            "y": y,
            "expanded_paths": [],
        })
        changed = getattr(self.target, "command_changed", None)
        if callable(changed):
            changed()
        self.state.selected = new_id
        self.selection = {new_id}
        self.refresh()

    def _promote_transient_token(self, token_id):
        """Open the variable dialog to name a transient value."""
        token = self._token_by_id(token_id)
        if token is None:
            return
        promote = getattr(self.host, "promote_transient", None)
        if callable(promote):
            promote(token.root)
        else:
            self._toast("Use variables\\promote to make this value reusable.")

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
        card = self.level.cards.get(hit.card)
        if card is None or self.level.cards.get(self._source["card"]) is None:
            return False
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
            out_port = hit.port if port.side == OUT else port
            in_port = port if port.side == OUT else hit.port
            if not self._compatible(out_port, in_port):
                return False
            # A project variable, the inputs of a block and its outputs are
            # not actions: a wire between two of them says nothing.
            return not (_standing_in(self.level.cards[source["card"]])
                        and _standing_in(card))
        return (hit.kind == "card" and port.side == OUT
                and bool(self._fillable(card)))

    def _compatible(self, out_port, in_port):
        """Whether the source kind fits the destination setting's type."""
        key = next(iter(getattr(in_port, "params", None) or []), "")
        if not in_port.owner or not key:
            return True
        from webstudio.actions.tree import iter_actions
        action = next((item for item in iter_actions(self.target.actions)
                       if str(item.get("id") or "") == str(in_port.owner)),
                      None)
        return action is not None and can_connect(out_port.kind, action, key)

    def _fillable(self, card):
        if card.kind not in ("action", "block") or card.action is None:
            return []
        return fillable_params(get_spec(card.node.name))

    def _rebind_same_variable(self, out_record, out_port, in_record, in_port,
                              container):
        """Move a wire between two instances of the same variable.

        The action already reads or writes that variable, so nothing in the
        project changes.  Only the view's port binding moves, which is
        cosmetic: no command, no undo, no save of different data.
        """
        if out_port.stub or in_port.stub:
            return False
        if not out_port.root or not in_port.root:
            return False
        if str(out_port.root) != str(in_port.root):
            return False
        if tuple(out_port.path) != tuple(in_port.path):
            return False
        if in_record.kind == "variable":
            card, side = in_record, IN
            other_record, other_port = out_record, out_port
        elif out_record.kind == "variable":
            card, side = out_record, OUT
            other_record, other_port = in_record, in_port
        else:
            return False
        if getattr(card, "variable", "") != str(out_port.root):
            return False
        # Name the wire by the action at its other end.  A variable/path
        # alone would move every wire of that variable at once.
        owner = str(getattr(other_port, "owner", "") or
                    getattr(other_record, "id", ""))
        port_key = tuple(getattr(other_port, "key", ()) or ())
        changed = self._try(edit.set_port_binding, card.id, side,
                            out_port.root, out_port.path, container,
                            owner, port_key)
        if changed:
            self.refresh()
        # Whether or not the binding needed changing, the variable reference
        # itself must not be rewritten.
        return changed is not None

    def _drop_wire(self, dx, dy):
        x = self._press_pos[0] + dx
        y = self._press_pos[1] + dy
        source = self._source
        hit = self.hit_at(x, y)
        container = self.current_container()
        if source["kind"] == "flow":
            self._drop_flow(source, hit, x, y, container)
            if hit is not None and self._target_ok(hit):
                self.refresh()
        elif self._target_ok(hit):
            self._drop_variable(source, hit, x, y)
            # A command changes the project, not the last scene.  Rebuild from
            # the actions so the new setting and wire appear immediately.  A
            # card with several possible inputs opens a menu first; rebuilding
            # now would destroy that menu before the user can choose.
            if getattr(self, "_popover", None) is None:
                self.refresh()
        elif (hit is None and source["side"] == OUT
              and source["port"].owner):
            # Dropping a connected output on empty space breaks its wire.
            if self._try(graph_commands.clear_output,
                         source["port"].owner, source["port"]):
                self.refresh()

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
        card = self.level.cards.get(hit.card)
        if card is None or not card.pins:
            return
        pin = hit.key if hit.kind == "pin" else card.pins[0].key
        self._try(edit.connect_flow, hit.card, pin, source["card"],
                  container)

    def _drop_variable(self, source, hit, x, y):
        port = source["port"]
        container = self.current_container()
        if hit.kind == "port":
            out_card, out_port = ((source["card"], port) if port.side == OUT
                                  else (hit.card, hit.port))
            in_card, in_port = ((hit.card, hit.port) if port.side == OUT
                                else (source["card"], port))
            out_record = self.level.cards.get(out_card)
            in_record = self.level.cards.get(in_card)
            if in_record is None or out_record is None:
                return
            if self._rebind_same_variable(
                    out_record, out_port, in_record, in_port, container):
                # Dropping a wire on another instance of the same variable
                # changes only where it is drawn: no command and no undo.
                return
            if port.side == IN and in_port.owner:
                # The wire was picked up at its input end.  Release the old
                # connection before making the new one at the drop point.
                self._try(graph_commands.detach_input, in_port.owner, in_port)
            if out_port.stub:
                # A result setting with no variable yet.  Dropping it on a
                # variable saves into that variable; dropping it on an action
                # input creates a transient value for the direct wire.
                if _standing_in(in_record):
                    self._try(graph_commands.set_output_to_variable,
                              out_port.owner, out_port, in_port.root,
                              in_port.path)
                elif (in_record.kind in ("action", "block", "branch")
                      and in_port.owner):
                    self._try(
                        graph_commands.connect_action_output,
                        out_port.owner, out_port, in_port.owner, in_port,
                        producer_type=out_port.kind)
                else:
                    self._toast("Give that result a variable first, or drop "
                                "it on a variable of the project.")
                return
            if in_port.stub:
                if out_port.owner:
                    # An action result dropped on a blank input is a direct
                    # wire: give it a transient value and a circle.  A
                    # project variable (no owner) is written into the setting
                    # instead, with no transient value in between.
                    self._try(graph_commands.connect_action_output,
                              out_port.owner, out_port, in_port.owner, in_port,
                              producer_type=out_port.kind)
                else:
                    self._try(graph_commands.bind_variable_output_to_input,
                              out_port.root, in_port.owner, in_port,
                              out_port.path)
                return
            if _standing_in(in_record):
                # Into a variable: the action saves its result there.
                self._try(graph_commands.set_output_to_variable,
                          out_port.owner, out_port, in_port.root, in_port.path)
                return
            if (not _standing_in(out_record)
                    and out_record.kind in ("action", "block", "branch")
                    and in_record.kind in ("action", "block", "branch")
                    and not out_port.stub and not in_port.stub
                    and out_port.owner and in_port.owner):
                # A direct action-to-action wire creates one transient value and
                # binds both sides to it.  The small circle names
                # that value later.
                self._try(graph_commands.connect_action_output,
                          out_port.owner, out_port, in_port.owner, in_port,
                          producer_type=out_port.kind)
                return
            self._try(graph_commands.bind_variable_output_to_input,
                      out_port.root, in_port.owner, in_port, out_port.path)
            return
        card = self.level.cards.get(hit.card)
        if card is None:
            return
        params = self._fillable(card)
        if len(params) == 1:
            self._fill(card, params[0], port)
            return
        self._popup([(f"Use as {param.label}",
                      lambda p=param: self._fill(card, p, port))
                     for param in params], x, y)

    def _fill(self, card, param, port):
        from webstudio.graph.model import IN, Port
        target_port = Port(IN, port.root, tuple(port.path),
                           params=[param.key], owner=card.id,
                           field=param.key, title=param.label, stub=True)
        if port.owner:
            # Dropping an action result on a card is the same gesture as
            # dropping it on one of the card's input rows: a direct wire makes
            # a transient when the output has no value yet.  Binding the
            # synthetic ``~action:setting`` stub would write a reference that
            # names no variable.
            self._try(graph_commands.connect_action_output,
                      port.owner, port, card.id, target_port,
                      producer_type=port.kind)
        else:
            self._try(graph_commands.bind_variable_output_to_input,
                      port.root, card.id, target_port, port.path)
        self.refresh()

    # -- adding ---------------------------------------------------------------------- #
    def add_here(self, position=None):
        """Add an action at the end of what is shown."""
        try:
            items = edit.container_list(self.target, self.current_container())
        except GraphEditError as exc:
            self._toast(exc)
            return
        self._add(items, len(items), position, detach=True)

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
        self._add(items, index, position, detach=False)

    def _add(self, items, index, position=None, detach=False):
        from webstudio.actions.ui.action_dialogs import AddActionDialog

        host = self.host
        if getattr(host, "is_running", False):
            return
        refuse = getattr(host, "refuse_edit", None)
        if callable(refuse) and refuse():
            return
        host.active_parent_list = items
        host.active_insert_index = max(0, min(int(index), len(items)))
        def on_added(action):
            if detach and action.get("id"):
                self._try(carry_out, f"actions\\pop\\{action['id']}")
            if position is not None:
                self._place_new(action, position)
        host.action_added_hook = None if (
            position is None and not detach) else on_added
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

    def _variable_card_connected(self, card_id):
        """Whether any wire still ends at this exact variable-card instance."""
        level = self.level
        return bool(level is not None and level.card_connected(card_id))

    def delete_selected(self):
        token = self._token_by_id(self.state.selected)
        if token is not None:
            self.state.selected = ""
            self._disconnect_token(token)
            return
        card = self.level.cards.get(self.state.selected) \
            if self.level is not None else None
        if card is None or not card.deletable:
            return
        if card.kind == "variable":
            self._remove_variable_card(card.id)
            return
        self.state.selected = ""
        self._try(edit.delete_card, card.id)

    def _remove_variable_card(self, card_id):
        """Delete an unconnected variable-card instance; keep the variable."""
        if self._variable_card_connected(card_id):
            self._toast("Disconnect this card's wires before removing it.")
            return
        self.state.selected = ""
        self._try(edit.delete_variable_card, card_id,
                  self.current_container())
        self.refresh()

    def _token_by_id(self, token_id):
        if not token_id or self.level is None:
            return None
        return next((item for item in getattr(self.level, "tokens", ())
                     if item.id == token_id), None)

    def _edge_port(self, edge, side):
        """The exact setting a wire end occupies, not just its node."""
        key = edge.src_key if side == OUT else edge.dst_key
        action_id = edge.src if side == OUT else edge.dst
        param = key[3] if len(key) > 3 else ""
        return Port(side, edge.root, tuple(key[2]),
                    params=[param] if param else [], owner=action_id)

    def _unbind_edge(self, edge):
        port = self._edge_port(edge, IN)
        if port.owner and port.params:
            self._try(graph_commands.unbind, port.owner, port, edge.root)
        else:
            # A wire into a variable card has no reader setting.  Break it at
            # the writer's actual output setting instead.
            port = graph_commands.output_port_for(
                self.target, edge.src, edge.root) or self._edge_port(edge, OUT)
            if port.owner and port.params:
                self._try(graph_commands.unbind, port.owner, port, edge.root)
        self.refresh()

    def _disconnect_token(self, token):
        self._try(graph_commands.disconnect_edge,
                  token.root, token.src, token.dst,
                  src_port=(graph_commands.output_port_for(
                      self.target, token.src, token.root)
                      or self._edge_port(token, OUT)),
                  dst_port=self._edge_port(token, IN))
        self.refresh()

    def _remove_wire(self, edge):
        self._unbind_edge(edge)

    def arrange(self):
        """Forget where cards and transient circles were put."""
        if self.level is None:
            return
        count = self._try(edit.clear_all_positions)
        if count == 0:
            self._toast("The graph is already arranged automatically.")
        else:
            self.refresh()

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
        popover.add_css_class("graph-menu-popover")
        popover.set_has_arrow(False)
        popover.set_position(Gtk.PositionType.BOTTOM)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        popover.set_pointing_to(rect)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        box.add_css_class("graph-menu")
        box.set_margin_top(2)
        box.set_margin_bottom(2)
        box.set_margin_start(2)
        box.set_margin_end(2)
        for label, callback in items:
            if label is None:
                box.append(Gtk.Separator())
                continue
            button = Gtk.Button(label=label)
            button.add_css_class("flat")
            button.add_css_class("graph-menu-item")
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

    def _open_card_menu(self, card_id, x, y):
        """The menu button on a card was pressed."""
        card = self.level.cards.get(card_id) if self.level else None
        if card is None or card.kind == "variable":
            # Variable cards have a trash button, not a menu.
            return
        self.state.selected = card.id
        self.selection = {card.id}
        self.invalidate_selection()
        self._popup(self._card_menu(card, self.to_graph(x, y)), x, y)

    def _card_menu(self, card, position):
        items = []
        if card.editable and card.action is not None:
            items.append(("Edit…", lambda: self.edit_card(card.id)))
        if card.openable:
            items.append(("Open", lambda: self.open_card(card.id)))
        if card.kind == "branch" and not card.out_of_tree:
            roles = [member.role for member in card.members]
            items.append((None, None))
            items.append(("Add Else If", lambda: self._add_branch(
                card.id, "else_if")))
            if "else" not in roles:
                items.append(("Add Else", lambda: self._add_branch(
                    card.id, "else")))
        if card.flows and not card.out_of_tree:
            items.append((None, None))
            items.append(("Add Action After…",
                          lambda: self._add_after_pin(
                              card.id, NEXT, position)))
        if card.kind in ("action", "block", "branch") \
                and not card.out_of_tree:
            items.append((None, None))
            # Keep the card itself, not just its id: a scene rebuild may
            # replace ``self.level`` while the menu is open.
            items.append(("Pop Out of Execution Order",
                          lambda: self._pop_out(card)))
        extra = self.call_menu_items(card) + self.extract_menu_items(card)
        if extra:
            items.append((None, None))
            items.extend(extra)
        if card.kind not in ("variable", "source", "inputs", "outputs") \
                and card.deletable:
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
        if keyval in (Gdk.KEY_v, Gdk.KEY_V):
            self.set_tool("select")
            return True
        if keyval in (Gdk.KEY_h, Gdk.KEY_H):
            self.set_tool("pan")
            return True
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
