# -*- coding: utf-8 -*-
"""Painting a whole scene must never raise after cosmetic changes."""

import unittest

import cairo

from webstudio.graph.layout import Box, layout_level
from webstudio.graph.scene import build_scene
from webstudio.ui.graph.painter import DARK, PaintState, Painter
from webstudio.variables import registry as reg


class PaintTest(unittest.TestCase):
    def test_paints_actions_and_variable_cards(self):
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "title"},
            {"id": "a2", "name": "String_Operation", "operation": "Length",
             "text": "@title", "save_to": "result"},
        ]
        state = {"graph": {"variable_cards": {}}, "actions": {"positions": {}}}
        scene = build_scene(
            actions, {"title": "x"},
            view_state=state,
            registry=[reg.Variable("title", type="string")])
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 1200, 800)
        cr = cairo.Context(surface)
        painter = Painter(DARK)
        view = Box(-100, -100, 2000, 1400)
        painter.paint(cr, scene.level, scene.layout, view,
                      PaintState(zoom=1.0), None)
        painter.paint_overlay(cr, scene.level, scene.layout, view,
                              PaintState(zoom=1.0), __import__(
                                  "webstudio.ui.graph.painter",
                                  fromlist=["Overlay"]).Overlay(), {})

    def test_wire_culling_includes_the_curve_bulge(self):
        view = Box(690, -10, 100, 60)
        self.assertTrue(Painter._visible((100, 0), (500, 0), view))

    def test_paints_an_expanded_variable_card(self):
        actions = [
            {"id": "a1", "name": "Set_Variable",
             "assignment": "user = {'name': 'A', 'age': 2}"},
            {"id": "a2", "name": "Open_URL", "url": "@user.name"},
        ]
        state = {"graph": {"variable_cards": {}}, "actions": {"positions": {}}}
        scene = build_scene(
            actions, {"user": {"name": "A", "age": 2}},
            expanded=("user",), view_state=state,
            registry=[reg.Variable("user", type="dictionary")],
            variable_cards=True)
        self.assertNotIn("@variables", scene.level.cards)
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 1200, 800)
        cr = cairo.Context(surface)
        painter = Painter(DARK)
        view = Box(-100, -100, 2000, 1400)
        painter.paint(cr, scene.level, scene.layout, view,
                      PaintState(zoom=1.0), None)


if __name__ == "__main__":
    unittest.main()
