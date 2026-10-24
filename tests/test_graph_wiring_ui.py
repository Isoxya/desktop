# -*- coding: utf-8 -*-
"""Dropping a result on a blank input creates a hidden wire and can undo it."""

import unittest
from unittest.mock import MagicMock

from webstudio.graph.layout import Box
from webstudio.graph.level import build_level
from webstudio.graph.model import IN, OUT, build_graph
from webstudio.graph.scene import build_scene
from webstudio.ui.graph.interaction import GraphInput


class Hit:
    def __init__(self, card, port, kind="port"):
        self.card = card
        self.port = port
        self.kind = kind
        self.near = False


class DropView(GraphInput):
    """Only the parts of GraphInput that a drop needs."""

    def __init__(self, actions):
        self.actions = actions
        self.variable_meta = []
        self.variables = {}
        self.view_state = None
        self.toasts = []
        self.hit = None
        self.is_running = False
        self.undo_stack = []
        self.rebuild()

    @property
    def target(self):
        return self

    def push_undo_state(self):
        pass

    def command_changed(self, variables=False):
        pass

    def edits_locked(self):
        return False

    def _toast(self, message):
        self.toasts.append(str(message))

    def _try(self, operation, *args, **kwargs):
        try:
            return operation(self.target, *args, **kwargs)
        except Exception as exc:
            self._toast(f"{type(exc).__name__}: {exc}")
            return None

    def hit_at(self, x, y):
        return self.hit

    def current_container(self):
        return ""

    def to_graph(self, x, y):
        return ((x - self.tx) / self.scale, (y - self.ty) / self.scale)

    def _rebuild_current(self):
        self.refresh()

    def rebuild(self):
        self.graph = build_graph(self.actions, {}, self.variable_meta)
        self.level = build_level(self.graph)
        self.refresh()

    def refresh(self):
        from webstudio.graph.layout import layout_level
        from webstudio.variables.registry import derive_hidden
        self.graph = build_graph(
            self.actions, {}, derive_hidden(self.actions, self.variable_meta))
        self.level = build_level(self.graph)
        from webstudio.graph import view_state as vs
        positions = vs.positions_for(self.view_state) if isinstance(
            self.view_state, dict) else {}
        positions = dict(positions)
        for card_id, card in self.level.cards.items():
            if card.action is not None and "graph_pos" in card.action:
                positions.setdefault(card_id, list(card.action["graph_pos"]))
        self.layout = layout_level(self.level, positions=positions)

    def port(self, card_id, key, side):
        card = self.level.cards[card_id]
        stubs = [field.out_stub if side == OUT else field.in_stub
                 for field in card.fields]
        return next(port for port in stubs
                    if port is not None and port.field == key)


class PopupDropView(DropView):
    """A drop view that records the delayed input menu instead of drawing it."""

    def __init__(self, actions):
        self.popup_items = []
        self._popover = None
        self.refreshes = 0
        super().__init__(actions)
        self.refreshes = 0

    def _popup(self, items, x, y):
        self.popup_items = list(items)
        self._popover = object()

    def refresh(self):
        self.refreshes += 1
        super().refresh()


class CardMenuView(GraphInput):
    """Only the parts of GraphInput that a card menu and delete need."""

    def __init__(self, level):
        from types import SimpleNamespace

        self.level = level
        self.expanded = set()
        self.state = SimpleNamespace(selected="")
        self.toasts = []

    def call_menu_items(self, card):
        return []

    def extract_menu_items(self, card):
        return []

    def _toast(self, message):
        self.toasts.append(str(message))

    def refresh(self):
        pass


class DropTest(unittest.TestCase):
    def _variable_level(self, connected):
        from webstudio.variables import registry as reg

        actions = ([{"id": "a1", "name": "Set_Variable",
                     "assignment": "user = 'Alice'"}]
                   if connected else [])
        variables = {"user": "Alice"}
        graph = build_graph(actions, variables, reg.from_values(variables))
        return build_level(graph, "", (), variable_cards=True)

    def _top_right_hit(self, level):
        from webstudio.graph.layout import (
            hit_test, layout_level, menu_rect,
        )

        layout = layout_level(level)
        box = layout.boxes["v:user"]
        rect = menu_rect(box)
        return hit_test(level, layout,
                        rect.x + rect.w / 2, rect.y + rect.h / 2)

    def test_clicking_a_transient_circle_opens_the_variable_dialog(self):
        from types import SimpleNamespace

        class Host:
            def __init__(self):
                self.promoted = []
                self.palette = []

            def promote_transient(self, name):
                self.promoted.append(name)

            def open_command_palette(self, line):
                self.palette.append(line)

        view = DropView([])
        view.host = Host()
        view._token_by_id = lambda token_id: SimpleNamespace(root="__value_1")

        view._promote_transient_token("token")

        self.assertEqual(view.host.promoted, ["__value_1"])
        self.assertEqual(view.host.palette, [])

    def test_a_connected_variable_card_has_no_trash_target(self):
        hit = self._top_right_hit(self._variable_level(True))
        self.assertNotEqual(getattr(hit, "kind", ""), "trash")

    def test_an_unconnected_variable_card_has_a_trash_target(self):
        hit = self._top_right_hit(self._variable_level(False))
        self.assertEqual(getattr(hit, "kind", ""), "trash")

    def test_deleting_a_connected_variable_card_is_refused(self):
        level = self._variable_level(True)
        view = CardMenuView(level)
        view.state.selected = "v:user"
        view.delete_selected()
        self.assertTrue(view.toasts)
        self.assertIn("Disconnect", view.toasts[0])

    def test_a_card_with_several_inputs_keeps_its_menu_open(self):
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "page_title"},
            {"id": "a2", "name": "String_Operation",
             "operation": "Length", "text": "", "save_to": ""},
        ]
        view = PopupDropView(actions)
        out = view.level.cards["a1"].outputs[0]
        view.hit = Hit("a2", None, kind="card")
        view._press_pos = (0, 0)
        view._source = {"kind": "var", "side": OUT, "card": "a1",
                        "port": out}
        view._drop_wire(0, 0)
        self.assertTrue(view.popup_items)
        self.assertEqual(view.refreshes, 0)

    def test_drop_on_a_blank_input_creates_a_hidden_value_and_token(self):
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "page_title"},
            {"id": "a2", "name": "String_Operation",
             "operation": "Length", "text": "", "save_to": ""},
        ]
        view = DropView(actions)
        out = view.level.cards["a1"].outputs[0]
        inp = view.port("a2", "text", "in")
        view.hit = Hit("a2", inp)
        view._drop_variable(
            {"kind": "var", "side": OUT, "card": "a1", "port": out},
            view.hit, 0, 0)
        self.assertEqual(view.toasts, [])
        self.assertEqual(actions[0]["save_to"], "__value_1")
        self.assertEqual(actions[1]["text"], "@__value_1")
        # Generated values are derived from the actions, not stored.
        from webstudio.variables.registry import derive_hidden
        derived = derive_hidden(actions, view.variable_meta)
        self.assertEqual([v.name for v in derived], ["__value_1"])
        # The window rebuilds the scene after command_changed().
        view.refresh()
        self.assertEqual([token.root for token in view.level.tokens],
                         ["__value_1"])
        self.assertEqual(len(view.graph.data_edges), 1)

    def test_dropping_a_direct_wire_refreshes_the_graph(self):
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "page_title"},
            {"id": "a2", "name": "String_Operation",
             "operation": "Length", "text": "", "save_to": ""},
        ]
        view = DropView(actions)
        out = view.level.cards["a1"].outputs[0]
        inp = view.port("a2", "text", "in")
        view._source = {"kind": "var", "side": OUT, "card": "a1",
                        "port": out}
        view._press_pos = (0, 0)
        view.hit_at = lambda x, y: Hit("a2", inp)
        view._drop_wire(0, 0)
        self.assertEqual(view.toasts, [])
        self.assertEqual(actions[0]["save_to"], "__value_1")
        self.assertEqual(actions[1]["text"], "@__value_1")
        self.assertEqual([token.root for token in view.level.tokens],
                         ["__value_1"])
        self.assertEqual(len(view.level.data_edges), 1)

    def test_dropping_an_empty_result_on_a_card_makes_a_transient(self):
        actions = [
            {"id": "a1", "name": "API_Call", "url": "x",
             "save_headers_to": ""},
            {"id": "a2", "name": "Prompt_AI", "prompt": "",
             "save_to": "ai_response"},
        ]
        view = DropView(actions)
        out = view.port("a1", "save_headers_to", OUT)
        view._drop_variable(
            {"kind": "var", "side": OUT, "card": "a1", "port": out},
            Hit("a2", None, kind="card"), 0, 0)
        self.assertEqual(view.toasts, [])
        self.assertEqual(actions[0]["save_headers_to"], "@__value_1")
        self.assertEqual(actions[1]["prompt"], "@__value_1")

    def test_dropping_a_default_result_on_a_card_makes_a_transient(self):
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "page_title"},
            {"id": "a2", "name": "Prompt_AI", "prompt": "",
             "save_to": "ai_response"},
        ]
        view = DropView(actions)
        out = view.level.cards["a1"].outputs[0]
        view._drop_variable(
            {"kind": "var", "side": OUT, "card": "a1", "port": out},
            Hit("a2", None, kind="card"), 0, 0)
        self.assertEqual(view.toasts, [])
        self.assertEqual(actions[0]["save_to"], "__value_1")
        self.assertEqual(actions[1]["prompt"], "@__value_1")

    def test_dropping_a_named_result_on_a_card_keeps_its_variable(self):
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "title"},
            {"id": "a2", "name": "Prompt_AI", "prompt": "",
             "save_to": "ai_response"},
        ]
        view = DropView(actions)
        out = view.level.cards["a1"].outputs[0]
        view._drop_variable(
            {"kind": "var", "side": OUT, "card": "a1", "port": out},
            Hit("a2", None, kind="card"), 0, 0)
        self.assertEqual(view.toasts, [])
        self.assertEqual(actions[0]["save_to"], "title")
        self.assertEqual(actions[1]["prompt"], "@title")

    def test_hovering_a_per_setting_port_finds_its_wire(self):
        from webstudio.graph.layout import hit_test
        from webstudio.ui.graph.painter import Painter
        actions = [
            {"id": "a1", "name": "Set_Variable", "assignment": "d = text"},
            {"id": "a2", "name": "String_Operation", "operation": "Trim",
             "text": "@d", "save_to": "x"},
        ]
        view = DropView(actions)
        port = next(p for p in view.level.cards["a2"].inputs
                    if "text" in p.params)
        point = view.layout.anchor("a2", port.key)
        hit = hit_test(view.level, view.layout, point[0], point[1])
        self.assertEqual(hit.kind, "port")
        self.assertEqual(len(hit.key), 4)
        edges = Painter._port_edges(
            view.level.cards["a2"], hit, view.level.data_edges)
        self.assertEqual([(edge.src, edge.dst) for edge in edges],
                         [("a1", "a2")])

    def test_wire_can_be_hit_and_removed(self):
        from webstudio.graph.layout import _curve_point, hit_test
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "page_title"},
            {"id": "a2", "name": "String_Operation", "operation": "Length",
             "text": "@page_title", "save_to": ""},
        ]
        view = DropView(actions)
        scene = build_scene(actions, {}, registry=view.variable_meta)
        view.level = scene.level
        view.layout = scene.layout
        edge = view.level.data_edges[0]
        start = view.layout.anchor(edge.src, edge.src_key)
        end = view.layout.anchor(edge.dst, edge.dst_key)
        point = _curve_point(start, end, 0.2)
        hit = hit_test(view.level, view.layout, point[0], point[1])
        self.assertEqual(hit.kind, "wire")
        self.assertIs(hit.key, edge)
        view._remove_wire(edge)
        self.assertEqual(view.toasts, [])
        # A named variable's writer is untouched; only the reader is removed.
        self.assertEqual(actions[0]["save_to"], "page_title")
        self.assertEqual(actions[1]["text"], "")
        view.refresh()
        self.assertEqual(view.level.data_edges, [])
        self.assertEqual(view.level.tokens, [])

    def test_double_clicking_a_wire_removes_it(self):
        from webstudio.graph.layout import _curve_point, hit_test
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "page_title"},
            {"id": "a2", "name": "String_Operation", "operation": "Length",
             "text": "@page_title", "save_to": ""},
        ]
        view = DropView(actions)
        scene = build_scene(actions, {}, registry=view.variable_meta)
        view.level = scene.level
        view.layout = scene.layout
        edge = view.level.data_edges[0]
        start = view.layout.anchor(edge.src, edge.src_key)
        end = view.layout.anchor(edge.dst, edge.dst_key)
        point = _curve_point(start, end, 0.2)
        view.hit = hit_test(view.level, view.layout, point[0], point[1])
        removed = []
        view._remove_wire = removed.append

        GraphInput._on_pressed(view, None, 1, 0, 0)
        self.assertEqual(removed, [])
        GraphInput._on_pressed(view, None, 2, 0, 0)

        self.assertEqual(removed, [edge])

    def test_removing_one_wire_keeps_other_wires_between_the_same_cards(self):
        actions = [
            {"id": "a1", "name": "Set_Variable", "assignment": "d = text"},
            {"id": "a2", "name": "String_Operation", "operation": "Trim",
             "text": "@d", "search": "@d", "replace": "@d", "save_to": "x"},
        ]
        view = DropView(actions)
        scene = build_scene(actions, {}, registry=view.variable_meta)
        view.level = scene.level
        view.layout = scene.layout
        self.assertEqual(len(view.level.data_edges), 3)
        removed = next(edge for edge in view.level.data_edges
                       if edge.dst_key[-1] == "text")
        view._remove_wire(removed)
        self.assertEqual(view.toasts, [])
        self.assertEqual(actions[1]["text"], "")
        self.assertEqual(actions[1]["search"], "@d")
        self.assertEqual(actions[1]["replace"], "@d")
        view.refresh()
        self.assertEqual(len(view.level.data_edges), 2)

    def test_dragging_from_an_input_detaches_its_old_wire(self):
        actions = [
            {"id": "a0", "name": "Get_Page_Title", "save_to": "old"},
            {"id": "a1", "name": "API_Call", "url": "x", "save_to": "",
             "save_headers_to": ""},
            {"id": "a2", "name": "String_Operation", "operation": "Length",
             "text": "@old", "save_to": ""},
        ]
        view = DropView(actions)
        scene = build_scene(actions, {}, registry=view.variable_meta)
        view.level = scene.level
        view.layout = scene.layout
        source = next(p for p in view.level.cards["a2"].inputs
                      if p.root == "old")
        target = next(p for p in [
            f.out_stub for f in view.level.cards["a1"].fields]
            if p is not None and p.field == "save_headers_to")
        view._drop_variable(
            {"kind": "var", "side": "in", "card": "a2", "port": source},
            Hit("a1", target), 0, 0)
        self.assertEqual(view.toasts, [])
        self.assertNotEqual(actions[2]["text"], "@old")
        self.assertTrue(actions[2]["text"].startswith("@__value_"))
        view.refresh()
        self.assertEqual([(e.src, e.dst) for e in view.graph.data_edges],
                         [("a1", "a2")])
        self.assertEqual(len(view.level.tokens), 1)

    def test_drop_on_another_instance_of_the_same_variable_is_cosmetic(self):
        from webstudio.graph import view_state as vs
        from webstudio.variables import registry as reg

        # ``page_title`` is Get_Page_Title's default destination, so it is not
        # a real output edge.  Use a destination the user actually chose.
        actions = [{"id": "a1", "name": "Get_Page_Title",
                    "save_to": "chosen_title"}]
        view = DropView(actions)
        view.variable_meta = [reg.Variable("chosen_title")]
        view.view_state = vs.empty_document()
        view.view_state["graph"]["variable_cards"][""] = [{
            "id": "chosen_title_copy", "variable": "chosen_title",
            "x": 420, "y": 60, "expanded_paths": [],
        }]
        scene = build_scene(
            actions, {}, registry=view.variable_meta,
            view_state=view.view_state, variable_cards=True)
        view.level = scene.level
        view.layout = scene.layout
        source = next(port for port in scene.level.cards["a1"].outputs
                      if port.root == "chosen_title")
        sink = scene.level.cards["chosen_title_copy"].inputs[0]
        view._drop_variable(
            {"kind": "var", "side": OUT, "card": "a1", "port": source},
            Hit("chosen_title_copy", sink), 0, 0)
        self.assertEqual(view.toasts, [])
        from webstudio.graph.level import wire_binding_key

        self.assertEqual(actions[0]["save_to"], "chosen_title")
        self.assertEqual(vs.bindings_for(view.view_state), {
            wire_binding_key(IN, "chosen_title", (), "a1",
                             source.key): "chosen_title_copy",
        })

    def test_drop_on_a_variable_card_sets_the_output(self):
        from webstudio.graph.scene import build_scene
        from webstudio.variables import registry as reg
        # ``source_value`` is a real, non-default output.  ``d`` is a declared
        # variable with a project value, so it has a primary card to drop onto.
        actions = [{"id": "a1", "name": "Get_Page_Title",
                    "save_to": "source_value"}]
        view = DropView(actions)
        view.variable_meta = [reg.Variable("d", has_initial=True)]
        scene = build_scene(
            actions, {"d": ""}, registry=view.variable_meta)
        view.level = scene.level
        view.layout = scene.layout
        source = next(p for p in scene.level.cards["a1"].outputs
                      if p.root == "source_value")
        sink = scene.level.cards["v:d"].inputs[0]
        hit = Hit("v:d", sink)
        view._drop_variable(
            {"kind": "var", "side": OUT, "card": "a1", "port": source},
            hit, 0, 0)
        self.assertEqual(view.toasts, [])
        self.assertEqual(actions[0]["save_to"], "d")

    def test_hidden_circle_stays_put_after_a_card_drop(self):
        from webstudio.graph import wiring
        from webstudio.variables import registry as reg
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "__value_1"},
            {"id": "a2", "name": "String_Operation", "operation": "Length",
             "text": "@__value_1", "save_to": ""},
        ]
        view = DropView(actions)
        view.variable_meta = [reg.Variable(
            "__value_1", hidden=True, generated=True)]
        view.refresh()
        token = view.level.tokens[0]
        before = view.layout.tokens[token.id]
        # Circles have their own place, like variable cards; dragging a card
        # must not drag the circle along.
        from webstudio.ui.graph.painter import Overlay
        view.overlay = Overlay(moving="a2", moving_offset=(60, 40))
        view._drop_card()
        after = view.layout.tokens[token.id]
        self.assertEqual(after, before)
        self.assertEqual(wiring.cleanup_orphans(view), [])

    def test_dragging_a_circle_paints_it_at_the_live_offset(self):
        from webstudio.ui.graph.painter import Painter
        from webstudio.variables import registry as reg
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "__value_1"},
            {"id": "a2", "name": "String_Operation", "operation": "Length",
             "text": "@__value_1", "save_to": ""},
        ]
        view = DropView(actions)
        view.variable_meta = [reg.Variable(
            "__value_1", hidden=True, generated=True)]
        view.refresh()
        token = view.level.tokens[0]
        stale = view.layout.tokens[token.id]
        seen, wires = [], []
        painter = Painter()
        painter._token_circle = lambda cr, point, root: seen.append(point)
        painter._wire_path = lambda cr, points: wires.append(points)

        whole = Box(-10000, -10000, 20000, 20000)
        painter.paint_moving_token(MagicMock(), view.level, view.layout,
                                   whole, token.id, (40, 25))
        moved = (stale[0] + 40, stale[1] + 25)
        self.assertEqual(seen, [moved])
        self.assertEqual(len(wires), 1)
        self.assertEqual(wires[0][1], moved)

    def test_dragging_a_card_moves_only_its_end_of_each_wire(self):
        from webstudio.ui.graph.painter import Painter
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "__value_1"},
            {"id": "a2", "name": "String_Operation", "operation": "Length",
             "text": "@__value_1", "save_to": ""},
        ]
        view = DropView(actions)
        scene = build_scene(actions, {}, registry=view.variable_meta)
        edge = scene.level.data_edges[0]
        start = scene.layout.anchor(edge.src, edge.src_key)
        end = scene.layout.anchor(edge.dst, edge.dst_key)
        token = scene.layout.token_roots[edge.root]

        class Context:
            def set_source_rgba(self, *args):
                pass

            def set_line_width(self, *args):
                pass

            def set_dash(self, *args):
                pass

            def stroke(self):
                pass

        seen = []
        painter = Painter()
        painter._curve = lambda cr, a, b, stretch: seen.append((a, b))
        painter._moving_data(Context(), scene.level, scene.layout,
                             "a2", (60, 40))
        self.assertEqual(seen, [
            (start, token),
            (token, (end[0] + 60, end[1] + 40)),
        ])

    def test_dropping_a_sidebar_variable_creates_a_graph_instance(self):
        import json
        from webstudio.ui.graph.view import GraphView
        from webstudio.variables import registry as reg
        view = DropView([])
        view.variables = {"d": {}}
        view.variable_meta = [reg.Variable("d")]
        view.view_state = {"graph": {"variable_cards": {}},
                           "actions": {"positions": {}}}
        view.host = view
        view.state = type("State", (), {"selected": ""})()
        view.selection = set()
        view.tx = view.ty = 0.0
        view.scale = 1.0
        view.hit_at = lambda x, y: None
        self.assertTrue(GraphView._on_variable_drop(
            view, None, json.dumps(["d"]), 320, 240))
        instances = view.view_state["graph"]["variable_cards"][""]
        self.assertEqual(len(instances), 1)
        self.assertEqual(instances[0]["variable"], "d")
        self.assertEqual((instances[0]["x"], instances[0]["y"]), (320, 240))
        self.assertFalse(GraphView._on_variable_drop(
            view, None, json.dumps(["missing"]), 0, 0))

    def test_removing_a_wire_to_a_variable_card_sends_an_edit_command(self):
        from webstudio.app.session import WindowCommandTarget
        from webstudio.variables import registry as reg

        class Window:
            def __init__(self):
                self.actions = [{"id": "a1", "name": "API_Call", "url": "x",
                                 "save_headers_to": "d"}]
                self.variables = {"d": {}}
                self.variable_meta = [reg.Variable("d")]
                self.view_state = None
                self.is_running = False
                self.undo_stack = []
                self.history = []

            def push_undo_state(self):
                pass

            def command_changed(self, variables=False):
                pass

            def edits_locked(self):
                return False

            def begin_command_batch(self):
                pass

            def end_command_batch(self):
                pass

            def record_command_history(self, *args):
                self.history.append(args[1])

        window = Window()
        view = DropView(window.actions)
        scene = build_scene(window.actions, window.variables,
                            registry=window.variable_meta)
        view.level = scene.level
        view.layout = scene.layout
        view._target = WindowCommandTarget(window)
        # DropView's target is its own adapter; give the test one that records.
        view.__class__ = type(
            "RecordingView", (DropView,),
            {"target": property(lambda self: self._target)})
        edge = view.level.data_edges[0]
        view._remove_wire(edge)
        self.assertEqual(window.history,
                         ["actions\\edit\\a1\\save_headers_to="])
        self.assertEqual(window.actions[0]["save_headers_to"], "")

    def test_dropping_an_output_on_empty_space_disconnects_it(self):
        actions = [{"id": "a1", "name": "API_Call", "url": "x",
                    "save_headers_to": "d"}]
        view = DropView(actions)
        scene = build_scene(actions, {}, registry=view.variable_meta)
        view.level = scene.level
        view.layout = scene.layout
        out = next(p for p in view.level.cards["a1"].outputs if p.root == "d")
        view.hit_at = lambda x, y: None
        view._press_pos = (0, 0)
        view._source = {"kind": "var", "side": OUT, "card": "a1",
                        "port": out}
        view._drop_wire(40, 40)
        self.assertEqual(view.toasts, [])
        self.assertEqual(actions[0]["save_headers_to"], "")

    def test_disconnect_clears_both_ends_and_removes_the_value(self):
        actions = [
            {"id": "a1", "name": "API_Call", "url": "x", "save_to": "",
             "save_headers_to": ""},
            {"id": "a2", "name": "String_Operation",
             "operation": "Length", "text": "", "save_to": ""},
        ]
        view = DropView(actions)
        out = view.port("a1", "save_headers_to", OUT)
        inp = view.port("a2", "text", "in")
        view.hit = Hit("a2", inp)
        view._drop_variable(
            {"kind": "var", "side": OUT, "card": "a1", "port": out},
            view.hit, 0, 0)
        view.refresh()
        self.assertEqual(len(view.level.tokens), 1)
        view._disconnect_token(view.level.tokens[0])
        self.assertEqual(actions[0]["save_headers_to"], "")
        self.assertEqual(actions[1]["text"], "")
        self.assertEqual(view.variable_meta, [])
        view.refresh()
        self.assertEqual(view.level.tokens, [])
        self.assertEqual(view.graph.data_edges, [])


class ExpansionStateTest(unittest.TestCase):
    """Expanding one variable card leaves the other instances alone."""

    def test_toggling_a_card_opens_only_that_instance(self):
        from webstudio.ui.graph.view import GraphView

        view = GraphView.__new__(GraphView)
        view.expanded_cards = {}
        view.path = []
        view.graph = object()
        view._rebuild_current = lambda: None
        view.toggle_variable("v:user")
        view.toggle_variable("user_copy")
        self.assertEqual(view.expanded_cards[""],
                         {"v:user", "user_copy"})
        view.toggle_variable("v:user")
        self.assertEqual(view.expanded_cards[""], {"user_copy"})
        view.path = ["block1"]
        view.toggle_variable("v:user")
        self.assertEqual(view.expanded_cards[""], {"user_copy"})
        self.assertEqual(view.expanded_cards["block1"], {"v:user"})


if __name__ == "__main__":
    unittest.main()
