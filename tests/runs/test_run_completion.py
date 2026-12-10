# -*- coding: utf-8 -*-
"""Each project card shows its own run.  Widgets are built, never shown."""

import time
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.support import REPO_ROOT, require_gtk
from tests.runs.test_run_registry import ManualScheduler, builder
from isoxya.app.events import (
    ActionStarted, RunFailed, RunFinished, UserPrompt,
)
from isoxya.app.run_outcome import STOPPED
from isoxya.icon_names import Icon
from isoxya.runs.registry import RunRegistry

PATH = "/tmp/example.isy"


class CardSourceTest(unittest.TestCase):
    def setUp(self):
        root = REPO_ROOT / "isoxya" / "ui" / "projects"
        self.cards = (root / "run_cards.py").read_text(encoding="utf-8")
        self.manager = (root / "manager.py").read_text(encoding="utf-8")

    def test_the_manager_no_longer_takes_over_for_a_run(self):
        self.assertFalse((REPO_ROOT / "isoxya" / "ui" / "projects" /
                          "run_view.py").exists())
        for gone in ("bottom_stack", "run_back_btn", "_enter_run_mode",
                     "_blocked_by_run", "journal_panel"):
            self.assertNotIn(gone, self.manager, gone)
            self.assertNotIn(gone, self.cards, gone)

    def test_playing_does_not_open_a_run_view(self):
        play = self.cards[self.cards.index("def on_play_project"):
                          self.cards.index("def _flash_card")]
        self.assertIn("self._registry.start(filepath)", play)
        self.assertIn("AlreadyRunning", play)
        self.assertNotIn("request_open_project", play)

    def test_editing_is_not_blocked_by_a_run(self):
        edit = self.manager[self.manager.index("def on_edit_project"):
                            self.manager.index("def on_open_file_clicked")]
        self.assertNotIn("_refuse_while_running", edit)
        self.assertNotIn("_registry", edit)

    def test_renaming_and_deleting_a_running_project_is_refused(self):
        self.assertIn('self._refuse_while_running(filepath, "delete")',
                      self.manager)
        self.assertIn('self._refuse_while_running(old_filepath, "rename")',
                      self.manager)

    def test_a_rebuilt_list_shows_runs_that_were_already_going(self):
        self.assertIn("self._render_card(row, self._registry.get(filepath))",
                      self.manager)

    def test_run_actions_are_icons_with_card_button_backgrounds(self):
        self.assertNotIn('Gtk.Button(label="Retry"', self.cards)
        self.assertNotIn('Gtk.Button(label="Skip"', self.cards)
        for icon in ("Icon.REFRESH", "Icon.SKIP", "Icon.QUESTION"):
            self.assertIn(icon, self.cards)
        self.assertIn("row.add_suffix(details)", self.cards)
        self.assertNotIn("widgets.dismiss", self.cards)
        helper = self.manager[
            self.manager.index("def _icon_button"):
            self.manager.index("def _show_error")]
        self.assertNotIn('add_css_class("flat")', helper)

    def test_card_actions_have_a_stable_order(self):
        self.assertLess(
            self.cards.index("row.add_suffix(details)"),
            self.cards.index("row.add_suffix(play)"))
        self.assertLess(
            self.cards.index("row.add_suffix(play)"),
            self.cards.index("row.add_suffix(controls)"))
        self.assertLess(
            self.manager.index("self._decorate_run_card(row, filepath)"),
            self.manager.index("row.add_suffix(menu_btn)"))

    def test_the_card_itself_opens_the_project_for_editing(self):
        self.assertNotIn("edit_btn", self.manager)
        self.assertNotIn("Icon.EDIT", self.manager)
        self.assertIn("row.set_activatable(True)", self.manager)
        self.assertIn('"activated"', self.manager)
        self.assertIn("self.on_edit_project(path)", self.manager)

    def test_automatic_runs_can_be_paused_per_machine(self):
        main = (REPO_ROOT / "isoxya" / "main.py").read_text(encoding="utf-8")
        self.assertIn("_decorate_automation_toggle", self.manager)
        self.assertIn("row.add_prefix(controls)", self.manager)
        # ActionRow.add_prefix() prepends, so adding the toggle after the run
        # status is what keeps it leftmost.
        self.assertLess(
            self.manager.index("self._decorate_run_card(row, filepath)"),
            self.manager.index(
                "self._decorate_automation_toggle(row, filepath)"))
        self.assertIn("project_automation.migrate_project(", self.manager)
        self.assertIn("project_automation.forget_project(filepath)",
                      self.manager)
        self.assertIn("is_enabled=is_project_enabled", main)

    def test_finished_runs_become_a_timestamped_journal_button(self):
        self.assertIn("last_run_time", self.cards)
        self.assertIn("last-run-badge", self.cards)
        self.assertIn("details.set_label(stamp)", self.cards)
        self.assertIn("class_for_outcome(outcome)", self.cards)
        self.assertNotIn("_apply_project_run_badge", self.cards)


@require_gtk
class CardTest(unittest.TestCase):
    def setUp(self):
        from gi.repository import Adw, Gtk
        from isoxya.ui.projects.manager import ProjectsDialog
        from isoxya.ui.projects.run_cards import ProjectRunCardsMixin

        self.scheduler = ManualScheduler()
        self.registry = RunRegistry(self.scheduler, builder())
        outer = self

        class Host(ProjectRunCardsMixin):
            _icon_button = staticmethod(ProjectsDialog._icon_button)

            def __init__(self):
                self._registry = outer.registry
                self._prompt_dialogs = {}
                self.mapped = False
                self.toasts = []
                self.opened = []

            def get_mapped(self):
                return self.mapped

            def _show_prompt(self, path, session):
                self.opened.append(path)

        self.host = Host()
        self.row = Adw.ActionRow(title="example", subtitle=PATH)
        self.row._ws_project_path = PATH
        self.play = Gtk.Button(
            icon_name=Icon.RUN,
            tooltip_text="Run this project")
        self.row._ws_play_button = self.play
        self.host.list_box = [self.row]
        self.registry.subscribe(self.host._on_run_changed)
        self.host._decorate_run_card(self.row, PATH)
        self.widgets = self.row._ws_run

    def start(self):
        session = self.registry.start(PATH)
        session.started_at = 1.0
        self.registry.tick()
        return session

    def visible(self, *names):
        return [n for n in ("retry", "skip", "answer", "pause", "stop")
                if getattr(self.widgets, n).get_visible()]

    @staticmethod
    def has_visible_arrow(button):
        pending = [button]
        while pending:
            widget = pending.pop()
            child = widget.get_first_child()
            while child is not None:
                if child.get_css_name() == "arrow" and child.get_visible():
                    return True
                pending.append(child)
                child = child.get_next_sibling()
        return False

    def test_an_idle_card_looks_as_it_always_did(self):
        self.assertEqual(self.row.get_subtitle(), PATH)
        self.assertFalse(self.widgets.controls.get_visible())
        self.assertFalse(self.widgets.prefix.get_visible())
        self.assertTrue(self.play.get_visible())
        self.assertEqual(self.play.get_icon_name(), Icon.RUN)
        self.assertFalse(self.widgets.details.get_visible())
        self.assertFalse(self.has_visible_arrow(self.widgets.details))

    def test_run_actions_are_icon_only_with_backgrounds(self):
        for button, icon in (
                (self.widgets.retry, Icon.REFRESH),
                (self.widgets.skip, Icon.SKIP),
                (self.widgets.answer, Icon.QUESTION)):
            self.assertEqual(button.get_icon_name(), icon)
            self.assertIsNone(button.get_label())
            self.assertFalse(button.has_css_class("flat"))
        for button in (self.widgets.pause, self.widgets.stop,
                       self.widgets.details):
            self.assertFalse(button.has_css_class("flat"))

    def _suffix_children(self):
        children = []
        child = self.widgets.controls.get_parent().get_first_child()
        while child is not None:
            children.append(child)
            child = child.get_next_sibling()
        return children

    def test_run_actions_keep_their_order_as_the_run_changes(self):
        def order():
            children = self._suffix_children()
            return [
                children.index(widget)
                for widget in (self.widgets.details, self.play,
                               self.widgets.controls)
            ]

        idle = order()
        self.assertEqual(idle, sorted(idle))
        session = self.start()
        session.apply(RunFailed(
            message="boom", failed_index=0, snapshot={}))
        session.in_progress = False
        self.registry.tick()
        self.assertEqual(order(), idle)

    def test_a_working_run_shows_a_spinner_status_and_controls(self):
        session = self.start()
        session.apply(ActionStarted(index=0, action={"name": "Click Link"}))
        self.registry.tick()
        self.assertTrue(self.widgets.spinner.get_visible())
        self.assertFalse(self.widgets.icon.get_visible())
        self.assertIn("Running · Click Link", self.row.get_subtitle())
        self.assertEqual(self.visible(), ["pause", "stop"])
        self.assertFalse(self.play.get_visible())
        self.assertEqual(self.row.get_tooltip_text(), PATH)

    def test_the_card_title_never_changes(self):
        self.start()
        self.assertEqual(self.row.get_title(), "example")

    def test_pausing_swaps_the_button_to_resume(self):
        self.start()
        self.registry.toggle_pause(PATH)
        self.assertEqual(self.widgets.pause.get_icon_name(), Icon.RUN)
        self.assertIn("Paused", self.row.get_subtitle())
        self.registry.toggle_pause(PATH)
        self.assertEqual(self.widgets.pause.get_icon_name(),
                         "media-playback-pause-symbolic")

    def test_a_failed_run_offers_retry_skip_and_stop(self):
        session = self.start()
        session.apply(RunFailed(
            message="Execution failed: boom", failed_index=0, snapshot={}))
        session.in_progress = False
        self.registry.tick()
        self.assertEqual(self.visible(), ["retry", "skip", "stop"])
        self.assertIn("Failed · Execution failed: boom",
                      self.row.get_subtitle())
        self.assertTrue(self.widgets.icon.has_css_class("warning"))
        self.assertFalse(self.widgets.spinner.get_visible())

    def test_a_good_run_leaves_a_green_timestamp_journal(self):
        session = self.start()
        session.apply(RunFinished("done", status="success"))
        session.teardown()
        session.finished_at_wall = 1_700_000_000
        self.host._on_run_changed(PATH, session)
        stamp = time.strftime("%H:%M", time.localtime(1_700_000_000))
        self.assertIn("Finished", self.row.get_subtitle())
        self.assertEqual(self.visible(), [])
        self.assertTrue(self.play.get_visible())
        self.assertEqual(self.play.get_icon_name(), Icon.RUN)
        self.assertFalse(self.play.has_css_class("run-success"))
        self.assertTrue(self.widgets.icon.has_css_class("success"))
        self.assertEqual(self.widgets.details.get_label(), stamp)
        self.assertIsNone(self.widgets.details.get_icon_name())
        self.assertTrue(self.widgets.details.has_css_class("last-run-badge"))
        self.assertTrue(self.widgets.details.has_css_class("run-success"))
        self.assertIsNotNone(self.widgets.details.get_popover())
        self.assertFalse(self.has_visible_arrow(self.widgets.details))

    def test_a_failed_run_leaves_a_red_timestamp_journal(self):
        session = self.start()
        session.apply(RunFinished(
            "boom", status="failed", error=RuntimeError("x")))
        session.teardown()
        session.finished_at_wall = 1_700_000_000
        self.host._on_run_changed(PATH, session)
        stamp = time.strftime("%H:%M", time.localtime(1_700_000_000))
        self.assertEqual(self.play.get_icon_name(), Icon.RUN)
        self.assertFalse(self.play.has_css_class("run-success"))
        self.assertTrue(self.widgets.icon.has_css_class("error"))
        self.assertEqual(self.widgets.details.get_label(), stamp)
        self.assertTrue(self.widgets.details.has_css_class("run-failed"))

    def test_dismissing_restores_the_plain_card(self):
        session = self.start()
        session.apply(RunFinished("done", status="success"))
        session.teardown()
        self.registry.dismiss(PATH)
        self.assertEqual(self.row.get_subtitle(), PATH)
        self.assertFalse(self.widgets.controls.get_visible())
        self.assertFalse(self.widgets.details.get_visible())
        self.assertEqual(self.play.get_icon_name(), Icon.RUN)

    def test_the_details_list_grows_with_the_run_and_resets(self):
        session = self.start()
        count = lambda: len(list(self.widgets.timeline))  # noqa: E731
        first = count()
        self.assertGreaterEqual(first, 0)
        session.apply(RunFinished("done", status="success"))
        session.teardown()
        self.host._on_run_changed(PATH, session)
        self.assertEqual(count(), len(session.entries))
        self.host._on_run_changed(PATH, session)
        self.assertEqual(count(), len(session.entries))
        self.registry.dismiss(PATH)
        self.assertEqual(count(), 0)

    def test_a_question_is_shown_when_the_window_is_on_screen(self):
        session = self.start()
        session.apply(UserPrompt(title="t", message="m", callback=print))
        self.host.mapped = False
        self.host._on_run_changed(PATH, session)
        self.assertEqual(self.host.opened, [])
        self.assertEqual(self.visible(), ["answer", "stop"])
        self.host.mapped = True
        self.host._on_run_changed(PATH, session)
        self.assertEqual(self.host.opened, [PATH])

    def test_the_buttons_drive_the_registry(self):
        session = self.start()
        self.widgets.pause.emit("clicked")
        self.assertTrue(session.headless.is_paused)
        headless = session.headless
        self.widgets.stop.emit("clicked")
        self.assertTrue(headless.stop_requested)
        self.assertEqual(session.outcome, STOPPED)

    def test_runs_on_other_cards_do_not_touch_this_one(self):
        other = self.registry.start("/tmp/other.isy")
        other.started_at = 1.0
        self.registry.tick()
        self.assertEqual(self.row.get_subtitle(), PATH)
        self.assertFalse(self.widgets.controls.get_visible())

    def test_a_card_built_after_the_run_started_shows_it(self):
        from gi.repository import Adw, Gtk

        self.start()
        row = Adw.ActionRow(title="example", subtitle=PATH)
        row._ws_project_path = PATH
        row._ws_play_button = Gtk.Button()
        self.host._decorate_run_card(row, PATH)
        self.assertIn("Running", row.get_subtitle())
        self.assertTrue(row._ws_run.spinner.get_visible())

    def test_an_archived_run_still_shows_its_timestamp_on_a_new_card(self):
        from gi.repository import Adw, Gtk

        session = self.start()
        session.apply(RunFinished("done", status="success"))
        session.teardown()
        session.finished_at_wall = 1_700_000_000
        self.registry._archive(session)
        row = Adw.ActionRow(title="example", subtitle=PATH)
        row._ws_project_path = PATH
        row._ws_play_button = Gtk.Button()
        self.host._decorate_run_card(row, PATH)
        stamp = time.strftime("%H:%M", time.localtime(1_700_000_000))
        details = row._ws_run.details
        self.assertEqual(details.get_label(), stamp)
        self.assertTrue(details.has_css_class("run-success"))
        self.assertIsNotNone(details.get_popover())


class CloseTest(unittest.TestCase):
    """The manager asks the application; it does not decide by itself."""

    def host(self, answer):
        from isoxya.ui.projects.run_cards import ProjectRunCardsMixin

        asked = []
        closed = []

        class Host(ProjectRunCardsMixin):
            def get_application(self):
                if answer is None:
                    return SimpleNamespace()
                return SimpleNamespace(
                    confirm_closing=lambda window, proceed: (
                        asked.append((window, proceed)) or answer))

            def close(self):
                closed.append(True)

        host = Host()
        host.asked, host.closed = asked, closed
        return host

    def test_a_close_the_application_wants_asked_about_is_held_back(self):
        host = self.host(True)
        self.assertTrue(host._on_run_close_request(host))
        self.assertEqual(len(host.asked), 1)
        self.assertIs(host.asked[0][0], host)

    def test_a_close_with_nothing_to_ask_goes_ahead(self):
        host = self.host(False)
        self.assertFalse(host._on_run_close_request(host))

    def test_an_application_without_the_question_lets_it_close(self):
        host = self.host(None)
        self.assertFalse(host._on_run_close_request(host))

    def test_agreeing_closes_without_asking_again(self):
        host = self.host(True)
        host._on_run_close_request(host)
        host.asked[0][1]()
        self.assertEqual(host.closed, [True])
        self.assertFalse(host._on_run_close_request(host))
        self.assertEqual(len(host.asked), 1)


class ApplicationRulesTest(unittest.TestCase):
    def test_only_a_close_that_ends_the_application_can_end_runs(self):
        from isoxya.main import IsoxyaApp

        class App:
            closing_would_end_runs = IsoxyaApp.closing_would_end_runs

            def __init__(self, others, background):
                self._others = others
                self._background = background

            def _other_windows_open(self, window):
                return self._others

            def _background_enabled(self):
                return self._background

        running = SimpleNamespace(active=lambda: [object()])
        idle = SimpleNamespace(active=lambda: [])
        patch = "isoxya.ui.run.scheduler.shared_registry"
        with mock.patch(patch, return_value=running):
            self.assertTrue(App(False, False).closing_would_end_runs(None))
            self.assertFalse(App(True, False).closing_would_end_runs(None))
            self.assertFalse(App(False, True).closing_would_end_runs(None))
        with mock.patch(patch, return_value=idle):
            self.assertFalse(App(False, False).closing_would_end_runs(None))


if __name__ == "__main__":
    unittest.main()
