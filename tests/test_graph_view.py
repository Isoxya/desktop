# -*- coding: utf-8 -*-
"""The Graph view in the real editor window: what the pointer does to the
workflow.  Opt in with WEBSTUDIO_GTK_TESTS=1."""

import os
import time
import unittest

from tests.support import require_gtk


def _spin(milliseconds):
    from gi.repository import GLib

    end = time.monotonic() + milliseconds / 1000
    context = GLib.MainContext.default()
    while time.monotonic() < end:
        while context.pending():
            context.iteration(False)
        time.sleep(0.003)


def _run_in_window(checks):
    """Run ``checks(window)`` inside a live editor window; re-raise."""
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gio

    failure = []

    def activate(app):
        try:
            import webstudio.ui.shell.session as session
            session.remember_project = lambda *a, **k: None
            import webstudio.ui.view_tutorials as tutorials
            tutorials.maybe_show_view_tutorial = lambda *a, **k: None
            from webstudio.app.window import MyAppWindow
            from webstudio.ui.shell.styles import install_window_css

            install_window_css()
            window = MyAppWindow(application=app)
            window.set_default_size(1400, 850)
            window.present()
            window.fullscreen()
            _spin(1200)
            checks(window)
        except BaseException as exc:    # report from the main loop
            failure.append(exc)
        finally:
            app.quit()

    app = Adw.Application(
        application_id="com.github.allaeddineomc.webstudio",
        flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.connect("activate", activate)
    app.run(["tests"])
    if failure:
        raise failure[0]


def _setv(text):
    return {"name": "Set_Variable", "assignment": text}


@unittest.skipUnless(os.environ.get("WEBSTUDIO_GTK_TESTS") == "1",
                     "opt-in GTK test")
class GraphViewEditingTest(unittest.TestCase):
    @require_gtk
    def test_editing_from_the_graph_changes_the_workflow(self):
        _run_in_window(self._checks)

    def _checks(self, window):
        from webstudio.actions.tree import ensure_action_ids
        from webstudio.graph.layout import TITLE_H, pin_anchor_key
        from webstudio.graph.level import IMPLICIT_ELSE

        window.actions[:] = [
            _setv("a = 1"), _setv("b = 2"),
            {"name": "If_Condition", "condition": "@a == 1",
             "children": [_setv("f = 1")]},
            {"name": "Else_Block", "children": []},
            {"name": "For_Each", "source": "@rows", "item_var": "row",
             "children": [_setv("g = @row"), _setv("h = @g")]},
            {"name": "Open_URL", "url": "https://x/@a"},
            _setv("total = 3"), _setv("k = @cfg.a")]
        ensure_action_ids(window.actions)
        window.variables["rows"] = [1, 2]
        window.variables["total"] = 0
        window.variables["cfg"] = {"a": 1, "b": 2}
        window.rebuild_list_box()
        window.show_center_view("graph")
        _spin(800)
        view = window.graph_view
        view.refresh()
        view.zoom_by(1.0 / view.scale)
        view.tx = view.ty = 10
        _spin(300)

        def ids():
            return [action["id"] for action in window.actions]

        def card_point(card_id):
            box = view.layout.boxes[card_id]
            return ((box.x + box.w / 2) * view.scale + view.tx,
                    (box.y + TITLE_H / 2) * view.scale + view.ty)

        def anchor_point(card_id, key):
            x, y = view.layout.anchor(card_id, key)
            return x * view.scale + view.tx, y * view.scale + view.ty

        def drag(start, end):
            view._on_drag_begin(None, *start)
            view._on_drag_update(None, end[0] - start[0], end[1] - start[1])
            view._on_drag_end(None, end[0] - start[0], end[1] - start[1])
            _spin(250)

        self.assertEqual(
            list(view.level.cards),
            ["@start", "a1", "a2", "a3", "a4", "a6", "a9", "a10", "a11",
             "@variables"])

        # Dragging a card remembers where it was put, as one undo step.
        before = len(window.undo_stack)
        x, y = card_point("a2")
        drag((x, y), (x + 120, y + 160))
        self.assertIsNotNone(window.actions[1].get("graph_pos"))
        self.assertEqual(len(window.undo_stack), before + 1)
        self.assertEqual(ids(), ["a1", "a2", "a3", "a5", "a6", "a9", "a10", "a11"])

        # A wire from the pin of one card to another runs it next.
        drag(anchor_point("a1", pin_anchor_key("out")), card_point("a9"))
        self.assertEqual(ids(), ["a1", "a9", "a2", "a3", "a5", "a6", "a10", "a11"])

        # The else path of an If takes a card in as its first action.
        pin = view.level.cards["a3"].pins[1]
        drag(anchor_point("a3", pin_anchor_key(pin.key)), card_point("a6"))
        else_block = [a for a in window.actions if a["id"] == "a5"][0]
        self.assertEqual([c["id"] for c in else_block["children"]], ["a6"])

        # A variable wire changes what the action reads.
        port = view.level.cards["a9"].inputs[0]
        source = view.level.cards["a2"].outputs[0]
        drag(anchor_point("a2", source.key), anchor_point("a9", port.key))
        url = [a for a in window.actions if a["id"] == "a9"][0]["url"]
        self.assertEqual(url, "https://x/@b")

        # An action's result is wired into a project variable: it saves there.
        pin = [p for p in view.level.cards["@variables"].inputs
               if p.root == "total"][0]
        source = view.level.cards["a2"].outputs[0]
        drag(anchor_point("a2", source.key),
             anchor_point("@variables", pin.key))
        assignment = [a for a in window.actions
                      if a["id"] == "a2"][0]["assignment"]
        self.assertTrue(assignment.startswith("total"), assignment)
        wired = {(e.src, e.dst) for e in view.level.data_edges
                 if e.dst == "@variables"}
        self.assertIn(("a2", "@variables"), wired)

        # A variable is one row until it is clicked open.
        card = view.level.cards["@variables"]
        cfg = [p for p in card.outputs if p.root == "cfg"][0]
        self.assertEqual((cfg.parts, cfg.expanded, cfg.children), (1, False, []))
        row = anchor_point("@variables", cfg.key)
        view._click(view.hit_at(row[0] - 60, row[1]))
        _spin(300)
        cfg = [p for p in view.level.cards["@variables"].outputs
               if p.root == "cfg"][0]
        self.assertEqual((cfg.expanded, [c.label for c in cfg.children]),
                         (True, [".a"]))
        view.toggle_variable("cfg")
        _spin(200)
        self.assertEqual(view.expanded, set())

        # The wires to project variables show for what is pointed at.
        self.assertTrue(view.level.quiet)
        pointed = anchor_point("@variables", cfg.key)
        view._set_hover(view.hit_at(pointed[0] - 60, pointed[1]))
        view.area.queue_draw()
        _spin(200)
        self.assertEqual(view.overlay.hover.kind, "port")

        # Delete and undo.
        view._click(view.hit_at(*card_point("a9")))
        view.delete_selected()
        _spin(250)
        self.assertNotIn("a9", ids())
        window.perform_undo()
        _spin(300)
        self.assertIn("a9", ids())

        # A block opens, shows its inside, and the way back works.
        blocks = [c for c in view.level.cards.values() if c.openable]
        view.open_container(blocks[0].id)
        _spin(300)
        self.assertEqual([c[0] for c in view.level.crumbs], ["", "a6"])
        self.assertIn("a7", view.level.cards)
        view.go_up()
        _spin(300)
        self.assertEqual(view.level.crumbs, [("", "Project")])

        # Menus open and close without trouble.
        view._on_context(None, 1, 200, 600)
        _spin(150)
        view._close_popover()
        x, y = card_point("a1")
        view._on_context(None, 1, x, y)
        _spin(150)
        view._close_popover()

        # Where a new card is dropped is remembered; arranging forgets it.
        window.action_added_hook = None
        view._place_new(window.actions[0], (500, 500))
        _spin(300)
        self.assertEqual(window.actions[0]["graph_pos"], [375, 485])
        view.arrange()
        _spin(300)
        self.assertTrue(all("graph_pos" not in a for a in window.actions))
        self.assertEqual(IMPLICIT_ELSE, "else")


if __name__ == "__main__":
    unittest.main()
