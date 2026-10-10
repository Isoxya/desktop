# -*- coding: utf-8 -*-
"""Wiring the settings of an action in the real Graph view.  Opt in with
WEBSTUDIO_GTK_TESTS=1."""

import os
import unittest

from tests.support import require_gtk
from tests.test_graph_view import _run_in_window, _spin


@unittest.skipUnless(os.environ.get("WEBSTUDIO_GTK_TESTS") == "1",
                     "opt-in GTK test")
class GraphFieldsWindowTest(unittest.TestCase):
    @require_gtk
    def test_empty_settings_take_wires_in_both_directions(self):
        _run_in_window(self._checks)

    def _checks(self, window):
        from webstudio.actions.registry import new_action
        from webstudio.actions.tree import ensure_action_ids

        first = {"name": "Set_Variable", "assignment": "a = 1"}
        opened = new_action("Open_URL")
        opened["url"] = ""
        call = new_action("API_Call")
        call["url"] = "https://x"
        call["save_status_to"] = ""
        total = {"name": "Set_Variable", "assignment": "total = 3"}
        window.actions[:] = [first, opened, call, total]
        window.variables["total"] = 0
        ensure_action_ids(window.actions)
        window.rebuild_list_box()
        window.show_center_view("graph")
        _spin(600)
        view = window.graph_view
        view.refresh()
        view.zoom_by(1.0 / view.scale)
        view.tx = view.ty = 10
        _spin(300)

        def row(card_id, key):
            return [r for r in view.level.cards[card_id].fields
                    if r.key == key][0]

        def point(card_id, port):
            x, y = view.layout.anchor(card_id, port.key)
            return x * view.scale + view.tx, y * view.scale + view.ty

        def drag(start, end):
            view._on_drag_begin(None, *start)
            view._on_drag_update(None, end[0] - start[0], end[1] - start[1])
            view._on_drag_end(None, end[0] - start[0], end[1] - start[1])
            _spin(300)

        # Every setting of every card is a row, wired or not.
        keys = [r.key for r in view.level.cards["a3"].fields]
        self.assertIn("url", keys)
        self.assertIn("save_status_to", keys)
        self.assertGreater(len(keys), 10)
        url = row("a2", "url")
        self.assertTrue(url.pin_in.stub)
        status = row("a3", "save_status_to")
        self.assertTrue(status.pin_out.stub)
        self.assertIn("No variable yet", view._port_tooltip(
            view.level.cards["a3"], status.pin_out))
        self.assertIn("Drag a variable here", view._port_tooltip(
            view.level.cards["a2"], url.pin_in))

        # A variable dropped on an empty setting fills it.
        source = view.level.cards["a1"].fields[0].pin_out
        drag(point("a1", source), point("a2", url.pin_in))
        self.assertEqual(window.actions[1]["url"], "@a")
        self.assertFalse(row("a2", "url").pin_in.stub)

        # An empty result dropped on a variable of the project saves there.
        project_pin = [p for p in view.level.cards["@variables"].inputs
                       if p.root == "total"][0]
        status = row("a3", "save_status_to")
        drag(point("a3", status.pin_out),
             point("@variables", project_pin))
        self.assertEqual(window.actions[2]["save_status_to"], "@total")
        self.assertFalse(row("a3", "save_status_to").pin_out.stub)

        # An empty result has no name to give another action: nothing
        # changes, and it says so.
        window.actions[2]["save_status_to"] = ""
        window.rebuild_list_box()
        view.refresh()
        _spin(300)
        before = [dict(a) for a in window.actions]
        status = row("a3", "save_status_to")
        toasts = []
        view._toast = lambda message: toasts.append(str(message))
        drag(point("a3", status.pin_out), point("a1", row("a1", "assignment")
                                                .pin_in or source))
        self.assertEqual([dict(a) for a in window.actions], before)
        self.assertEqual(len(toasts), 1)
        self.assertIn("Give that result a variable first", toasts[0])

        # Moving the card carries its rows along.
        box = view.layout.boxes["a2"]
        x, y = (box.x + 60) * view.scale + view.tx, (box.y + 12) * view.scale \
            + view.ty
        drag((x, y), (x + 80, y + 120))
        moved = view.layout.boxes["a2"]
        pin = row("a2", "url").pin_in
        self.assertEqual(view.layout.anchor("a2", pin.key)[0], moved.x)


if __name__ == "__main__":
    unittest.main()
