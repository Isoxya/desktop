# -*- coding: utf-8 -*-
"""GTK tests for the tour overlay and its per-window steps."""

import unittest
from types import SimpleNamespace

from tests.support import require_gtk


@require_gtk
class TourOverlayTest(unittest.TestCase):
    def _host(self):
        from gi.repository import Gtk

        host = Gtk.Overlay()
        host.set_child(Gtk.Label(label="host"))
        return host

    def _tour(self, steps, on_finish=None, on_skip=None):
        from webstudio.ui.onboarding import show_tour

        host = self._host()
        tour = show_tour(host, steps, on_finish=on_finish, on_skip=on_skip)
        self.addCleanup(self._destroy, tour)
        return host, tour

    @staticmethod
    def _destroy(tour):
        try:
            if tour is not None and not tour._closed:
                tour._skip()
        except Exception:
            pass

    def _steps(self):
        from webstudio.ui.onboarding import TourStep

        return [TourStep("One"), TourStep("Two"), TourStep("Three")]

    def test_a_tour_starts_on_its_first_step(self):
        _host, tour = self._tour(self._steps())
        self.assertEqual(tour.index, 0)
        tour._advance()
        self.assertTrue(tour.dots[1].has_css_class("tour-dot-active"))
        self.assertFalse(tour.dots[0].has_css_class("tour-dot-active"))
        tour._back()
        self.assertEqual(len(tour.dots), 3)
        self.assertTrue(tour.dots[0].has_css_class("tour-dot-active"))
        self.assertFalse(tour.dots[1].has_css_class("tour-dot-active"))
        self.assertEqual(tour.next_btn.get_label(), "Next")
        self.assertFalse(tour.back_btn.get_sensitive())
        self.assertFalse(tour.next_btn.has_css_class("suggested-action"))
        self.assertTrue(tour.next_btn.has_css_class("tour-next"))

    def test_the_dim_lets_clicks_through_but_the_card_is_clickable(self):
        _host, tour = self._tour(self._steps())
        self.assertFalse(tour.dim.get_can_target())
        self.assertFalse(tour.card.get_can_target())
        tour._reveal_card(10, 10)
        self.assertTrue(tour.card.get_can_target())
        self.assertEqual(tour.card.get_opacity(), 1.0)

    def test_a_huge_target_is_not_highlighted(self):
        from types import SimpleNamespace

        _host, tour = self._tour(self._steps())
        real_dim = tour.dim
        tour.dim = SimpleNamespace(
            get_width=lambda: 1000, get_height=lambda: 800)
        try:
            # A whole view: no highlight, so the text sits on the dim.
            tour._href = lambda: (0.0, 0.0, 900.0, 700.0)
            self.assertIsNone(tour._hole())
            self.assertTrue(tour._hole_skipped)
            # A button-sized target keeps its highlight.
            tour._href = lambda: (40.0, 40.0, 200.0, 90.0)
            self.assertEqual(tour._hole(), (40.0, 40.0, 200.0, 90.0))
            self.assertFalse(tour._hole_skipped)
            # A side panel is still highlighted.
            tour._href = lambda: (800.0, 0.0, 1000.0, 800.0)
            self.assertIsNotNone(tour._hole())
        finally:
            tour.dim = real_dim

    def test_offscreen_targets_do_not_stretch_the_highlight(self):
        from webstudio.ui.onboarding import TourStep

        def target(x, y, width, height):
            return SimpleNamespace(
                get_mapped=lambda: True,
                compute_bounds=lambda _target: (
                    True, SimpleNamespace(
                        origin=SimpleNamespace(x=x, y=y),
                        size=SimpleNamespace(width=width, height=height))))

        visible = target(40, 40, 160, 50)
        below = target(100, 900, 40, 40)
        _host, tour = self._tour([
            TourStep("One", targets=(visible, below))])
        real_dim = tour.dim
        tour.dim = SimpleNamespace(
            get_width=lambda: 1000, get_height=lambda: 800)
        try:
            self.assertEqual(tour._href(), (40.0, 40.0, 200.0, 90.0))
            tour.steps = (TourStep("Two", targets=(below,)),)
            tour.index = 0
            self.assertIsNone(tour._href())
        finally:
            tour.dim = real_dim

    def test_next_and_back_walk_the_steps(self):
        _host, tour = self._tour(self._steps())
        tour._advance()
        self.assertEqual(tour.index, 1)
        self.assertTrue(tour.back_btn.get_sensitive())
        tour._advance()
        self.assertEqual(tour.index, 2)
        self.assertEqual(tour.next_btn.get_label(), "Done")
        self.assertFalse(tour.skip_btn.get_visible())
        tour._back()
        self.assertEqual(tour.index, 1)

    def test_done_on_the_last_step_reports_finished(self):
        finished = []
        _host, tour = self._tour(self._steps(), on_finish=lambda: finished.append(1))
        tour._advance()
        tour._advance()
        tour._advance()
        self.assertEqual(finished, [1])
        self.assertTrue(tour._closed)

    def test_skip_reports_skipped_not_finished(self):
        finished = []
        skipped = []
        _host, tour = self._tour(
            self._steps(),
            on_finish=lambda: finished.append(1),
            on_skip=lambda: skipped.append(1),
        )
        tour._skip()
        self.assertEqual(skipped, [1])
        self.assertEqual(finished, [])
        self.assertTrue(tour._closed)

    def test_escape_skips_the_tour(self):
        from gi.repository import Gdk

        skipped = []
        _host, tour = self._tour(
            self._steps(), on_skip=lambda: skipped.append(1))
        self.assertTrue(tour._on_key_pressed(None, Gdk.KEY_Escape, 0, 0))
        self.assertEqual(skipped, [1])

    def test_a_step_note_runs_when_it_is_shown(self):
        from webstudio.ui.onboarding import TourStep

        shown = []
        steps = [
            TourStep("One", on_show=lambda: shown.append(1)),
            TourStep("Two", on_show=lambda: shown.append(2)),
        ]
        _host, tour = self._tour(steps)
        self.assertEqual(shown, [1])
        tour._advance()
        self.assertEqual(shown, [1, 2])


@require_gtk
class StepBuilderTest(unittest.TestCase):
    def test_the_manager_tour_points_at_create_and_open(self):
        from gi.repository import Gtk

        from webstudio.ui.onboarding import manager_steps

        create = Gtk.Button(label="Create")
        open_file = Gtk.Button(label="Open")
        steps = manager_steps(SimpleNamespace(
            btn_new_project=create, btn_open_file=open_file))
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[0].title, "Welcome to WebStudio")
        self.assertTrue(steps[0].hero)
        self.assertEqual(steps[0].icon_size, 96)
        self.assertEqual(steps[1].targets, (create, open_file))
        self.assertEqual([row[1] for row in steps[1].rows],
                         ["Create New", "Open File"])

    def test_the_welcome_explains_what_the_app_does(self):
        from webstudio.ui.onboarding import manager_steps

        welcome = manager_steps(SimpleNamespace())[0]
        self.assertIn("without writing code", welcome.body)
        self.assertEqual(
            [row[1] for row in welcome.rows],
            ["Build", "Record", "Ask AI", "Run"])

    def test_the_editor_tour_points_at_buttons_and_opens_nothing(self):
        from gi.repository import Gtk

        from webstudio.ui.onboarding import editor_steps

        names = ("var_sidebar_toggle_btn", "settings_btn", "projects_btn",
                 "center_view_switcher", "browser_sidebar_toggle_btn",
                 "search_btn", "play_btn")
        editor = SimpleNamespace(**{name: Gtk.Button() for name in names})
        steps = editor_steps(editor)
        self.assertEqual(
            [step.title for step in steps],
            ["Library, Settings & Projects", "Four ways to work",
             "Browser & Search", "Run Automation",
             "Open anything to learn it"])
        self.assertEqual(
            steps[0].targets,
            (editor.var_sidebar_toggle_btn, editor.settings_btn,
             editor.projects_btn))
        self.assertEqual(steps[3].targets, (editor.play_btn,))
        # The tour never switches a view or opens a panel by itself.
        self.assertTrue(all(step.on_show is None for step in steps))


@require_gtk
class ViewTutorialTest(unittest.TestCase):
    def setUp(self):
        import copy
        from unittest import mock

        from webstudio.settings import onboarding

        self.onboarding = onboarding
        self.store = {"onboarding": {"stage": "done"}}
        for name, side in (
                ("read_app_settings", lambda: copy.deepcopy(self.store)),
                ("write_app_settings",
                 lambda data: self.store.update(copy.deepcopy(data)) or True)):
            patcher = mock.patch.object(onboarding, name, side_effect=side)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _window(self, **extra):
        from gi.repository import Gtk

        host = Gtk.Overlay()
        host.set_child(Gtk.Label(label="x"))
        graph = Gtk.Box()
        graph.controls = Gtk.Box()
        values = dict(
            window_overlay=host, get_mapped=lambda: True,
            graph_view=graph,
            configure_view=Gtk.Box(), main_stack=Gtk.Box(),
            center_add_btn=Gtk.Button(), list_add_btn=Gtk.Button(),
            ai_input=Gtk.Box(), ai_send_btn=Gtk.Button(),
            ai_mode_btn=Gtk.Button(), var_content_widget=Gtk.Box(),
            add_var_btn=Gtk.Button(), browser_content_widget=Gtk.Box(),
            record_btn=Gtk.Button(), eyedropper_btn=Gtk.Button(),
            center_view_stack=SimpleNamespace(
                get_visible_child_name=lambda: "actions",
                get_child_by_name=lambda name: Gtk.Box()),
            _vars_shown=True, _browser_shown=True)
        values.update(extra)
        return SimpleNamespace(**values)

    def _close(self, tour):
        if tour is not None and not tour._closed:
            tour._skip()

    def test_every_view_has_a_tutorial_with_real_targets(self):
        from webstudio.ui.view_tutorials import view_steps

        window = self._window()
        for view in self.onboarding.VIEWS:
            if view == "settings":
                continue
            steps = view_steps(window, view)
            self.assertTrue(steps, view)
            self.assertTrue(all(step.targets for step in steps), view)
            self.assertTrue(all(step.on_show is None for step in steps))

    def test_the_first_open_shows_the_tutorial_and_marks_it_seen(self):
        from webstudio.ui.view_tutorials import maybe_show_view_tutorial

        window = self._window()
        tour = maybe_show_view_tutorial(window, "library")
        self.addCleanup(self._close, tour)
        self.assertIsNotNone(tour)
        self.assertIs(window._interface_tour, tour)
        self.assertEqual(self.onboarding.views_seen(), [])
        tour._skip()
        self.assertEqual(self.onboarding.views_seen(), ["library"])
        self.assertIsNone(window._interface_tour)
        self.assertIsNone(maybe_show_view_tutorial(window, "library"))

    def test_nothing_shows_while_the_first_run_tour_is_pending(self):
        from webstudio.ui.view_tutorials import maybe_show_view_tutorial

        self.onboarding.set_onboarding_stage("editor")
        self.assertIsNone(maybe_show_view_tutorial(self._window(), "browser"))

    def test_a_view_that_is_not_open_shows_nothing(self):
        from webstudio.ui.view_tutorials import maybe_show_view_tutorial

        window = self._window(_browser_shown=False)
        self.assertIsNone(maybe_show_view_tutorial(window, "browser"))
        window = self._window()
        self.assertIsNone(maybe_show_view_tutorial(window, "configure"))

    def test_another_tour_on_screen_blocks_a_tutorial(self):
        from webstudio.ui.view_tutorials import maybe_show_view_tutorial

        window = self._window(_interface_tour=object())
        self.assertIsNone(maybe_show_view_tutorial(window, "library"))

    def test_the_settings_tutorial_skips_hidden_rows(self):
        from gi.repository import Gtk

        from webstudio.ui.view_tutorials import view_steps

        class Split:
            collapsed = False

            def get_collapsed(self):
                return self.collapsed

        row = Gtk.ListBoxRow()
        split = Split()
        window = SimpleNamespace(
            _rows={"ai_settings": row}, split_view=split,
            sidebar_list=Gtk.ListBox())
        steps = view_steps(window, "settings")
        self.assertEqual(steps[1].targets, (row,))
        split.collapsed = True
        steps = view_steps(window, "settings")
        self.assertEqual(steps[0].targets, ())
        self.assertEqual(steps[1].targets, ())


@require_gtk
class TextPlacementTest(unittest.TestCase):
    def test_text_is_placed_next_to_the_highlight(self):
        from webstudio.ui.onboarding import TourOverlay

        place = TourOverlay._text_position
        # No highlight: centered.
        self.assertEqual(place(None, 200, 100, 800, 600), (300, 250))
        # Highlight at the top-left: text goes below it.
        self.assertEqual(place((40, 40, 200, 90), 200, 100, 800, 600),
                         (20, 108))
        # Highlight at the bottom-right: text goes above it.
        self.assertEqual(place((600, 500, 760, 560), 200, 100, 800, 600),
                         (580, 382))
        # No room above or below: text goes to the right.
        self.assertEqual(place((100, 100, 300, 160), 200, 100, 800, 260),
                         (318, 80))
        # Highlight fills the area: fall back to center.
        self.assertEqual(place((0, 0, 800, 600), 200, 100, 800, 600),
                         (300, 250))
        # A highlight outside the window must not move the card outside it.
        self.assertEqual(place((100, 900, 300, 940), 200, 100, 800, 600),
                         (300, 250))
        self.assertEqual(place((900, 100, 940, 300), 200, 100, 800, 600),
                         (300, 250))

    def test_small_movements_do_not_count_as_jumps(self):
        from webstudio.ui.onboarding import TourOverlay

        self.assertFalse(TourOverlay._pos_changed((100, 100), (101, 102)))
        self.assertTrue(TourOverlay._pos_changed((100, 100), (104, 100)))
        self.assertTrue(TourOverlay._pos_changed(None, (100, 100)))
        self.assertFalse(TourOverlay._hole_changed((0, 0, 100, 40),
                                                   (1, 1, 101, 41)))
        self.assertTrue(TourOverlay._hole_changed((0, 0, 100, 40),
                                                  (0, 0, 140, 40)))


if __name__ == "__main__":
    unittest.main()


@require_gtk
class OnboardingFlowTest(unittest.TestCase):
    def setUp(self):
        import copy
        from unittest import mock

        from webstudio.settings import onboarding

        self.onboarding = onboarding
        store = {}
        for name, side in (
                ("read_app_settings", lambda: copy.deepcopy(store)),
                ("write_app_settings",
                 lambda data: store.update(copy.deepcopy(data)) or True)):
            patcher = mock.patch.object(onboarding, name, side_effect=side)
            patcher.start()
            self.addCleanup(patcher.stop)
        idle = mock.patch("webstudio.main.GLib.idle_add",
                          side_effect=lambda fn, *a: fn(*a))
        idle.start()
        self.addCleanup(idle.stop)
        self.tutorials = []
        tutorial = mock.patch(
            "webstudio.ui.view_tutorials.maybe_show_view_tutorial",
            side_effect=lambda window, view: self.tutorials.append(view))
        tutorial.start()
        self.addCleanup(tutorial.stop)

    def _app(self, **extra):
        from webstudio.main import WebStudioApp

        stub = SimpleNamespace(**extra)
        for name in ("_on_manager_tour_finished", "_on_editor_tour_finished",
                     "_maybe_show_editor_onboarding", "_dismiss_tours",
                     "start_onboarding", "stop_onboarding",
                     "_show_onboarding_on_manager"):
            setattr(stub, name, getattr(WebStudioApp, name).__get__(stub))
        stub._skip_onboarding = WebStudioApp._skip_onboarding
        return stub

    def test_the_manager_tour_hands_over_to_an_open_editor(self):
        started = []
        editor = SimpleNamespace(
            get_visible=lambda: True, present=lambda: None,
            start_interface_tour=lambda **kw: started.append(kw))
        app = self._app(_main_window=editor)
        app._on_manager_tour_finished()
        self.assertEqual(self.onboarding.onboarding_stage(), "editor")
        self.assertEqual(len(started), 1)

    def test_the_manager_tour_waits_when_the_editor_is_hidden(self):
        started = []
        editor = SimpleNamespace(
            get_visible=lambda: False,
            start_interface_tour=lambda **kw: started.append(kw))
        app = self._app(_main_window=editor)
        app._on_manager_tour_finished()
        self.assertEqual(self.onboarding.onboarding_stage(), "editor")
        self.assertEqual(started, [])

    def test_the_editor_tour_ends_without_opening_anything(self):
        opened = []
        editor = SimpleNamespace(
            open_settings_window=lambda: opened.append(1))
        app = self._app()
        app._on_editor_tour_finished(editor)
        self.assertEqual(self.onboarding.onboarding_stage(), "done")
        self.assertEqual(opened, [])
        # The editor is showing Edit, so that view explains itself next.
        self.assertEqual(self.tutorials, ["actions"])

    def test_skipping_ends_the_tour_and_every_tutorial(self):
        app = self._app()
        app._skip_onboarding()
        self.assertEqual(self.onboarding.onboarding_stage(), "done")
        self.assertEqual(self.onboarding.views_seen(),
                         list(self.onboarding.VIEWS))

    def test_start_restarts_from_welcome_and_stop_ends_every_tour(self):
        closed = []
        tour = SimpleNamespace(
            _closed=False, _close=lambda cb: closed.append(cb))
        manager_tours = []
        manager = SimpleNamespace(
            _interface_tour=tour,
            start_interface_tour=lambda **kw: manager_tours.append(kw))
        app = self._app(
            _project_manager_window=manager, _main_window=None,
            open_project_manager=lambda: manager)
        self.onboarding.set_onboarding_stage("done")
        self.onboarding.mark_all_views_seen()
        app.start_onboarding()
        self.assertEqual(self.onboarding.onboarding_stage(), "welcome")
        self.assertEqual(self.onboarding.views_seen(), [])
        self.assertEqual(closed, [None])
        self.assertEqual(len(manager_tours), 1)
        self.assertTrue(manager_tours[0]["include_welcome"])
        app.stop_onboarding()
        self.assertEqual(self.onboarding.onboarding_stage(), "done")
        self.assertEqual(self.onboarding.views_seen(),
                         list(self.onboarding.VIEWS))
        self.assertEqual(len(closed), 2)
