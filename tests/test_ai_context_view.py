# -*- coding: utf-8 -*-
"""GTK structure tests for the context ring and automatic compaction."""

import unittest
from unittest import mock

from tests.support import require_gtk


@require_gtk
class ContextRingTest(unittest.TestCase):
    def _ring(self):
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from webstudio.ai.ui.context import ContextRing

        return Gtk, ContextRing()

    def test_a_known_window_warns_as_it_fills(self):
        _Gtk, ring = self._ring()
        ring.set_usage(50, 100, 0.5, True)
        self.assertFalse(ring.has_css_class("warning"))
        self.assertFalse(ring.has_css_class("full"))

        ring.set_usage(85, 100, 0.85, True)
        self.assertTrue(ring.has_css_class("warning"))
        self.assertFalse(ring.has_css_class("full"))

        ring.set_usage(99, 100, 0.99, True)
        self.assertTrue(ring.has_css_class("full"))

    def test_an_unknown_window_has_no_warning_state(self):
        _Gtk, ring = self._ring()
        ring.set_usage(500, 0, 0.0, False)
        self.assertFalse(ring.has_css_class("warning"))
        self.assertFalse(ring.has_css_class("full"))

    def test_a_model_without_a_window_requests_its_details(self):
        from webstudio.settings.ui.forms.ai_provider import AISettingsDialog

        self.assertTrue(AISettingsDialog._metadata_needs_details({
            "max_output_tokens": 4096}))
        self.assertFalse(AISettingsDialog._metadata_needs_details({
            "context_window": 8192}))

    def test_the_ring_is_drawn_around_the_button(self):
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        from webstudio.ai.ui.context import ContextMeter
        from webstudio.icon_names import Icon

        button = Gtk.Button(icon_name=Icon.SUBFLOWS)
        meter = ContextMeter(button)
        self.assertIs(meter.get_child(), button)
        self.assertIsInstance(meter.ring, Gtk.DrawingArea)
        self.assertEqual(button.get_margin_start(), 4)
        self.assertEqual(button.get_margin_end(), 4)
        self.assertFalse(meter.ring.get_can_target())


@require_gtk
class CompactionControlsTest(unittest.TestCase):
    def _host(self):
        from gi.repository import Gtk

        from webstudio.ai.ui.context import AIContextMixin

        class Host(AIContextMixin):
            def __init__(self):
                self.ai_chat = [
                    {"role": "user", "content": "old question " * 500},
                    {"role": "assistant", "content": "old answer " * 500},
                    {"role": "user", "content": "recent question"},
                    {"role": "assistant", "content": "recent answer"},
                ]
                self.ai_config = {
                    "model": "m",
                    "model_metadata": {"m": {"context_window": 1000}},
                }
                self.ai_busy = False
                self.is_running = False
                self._ai_compact_in_progress = False
                self._ai_compact_generation = 7
                self._ai_context_stats = {
                    "used": 100,
                    "window": 1000,
                    "fraction": 0.1,
                    "ratio": 0.1,
                    "known": True,
                }
                self._ai_auto_compact_signature = None
                self.rendered = 0
                self.saved = False
                self.status = ""
                self.reset = False

            def _ai_chat_ready(self):
                return True

            def _ai_update_send_button(self):
                pass

            def _ai_reset_for_transcript_change(self):
                self.reset = True

            def _ai_describe_error(self, error):
                return str(error)

            def _ai_now(self):
                return "10:00"

            def _ai_new_message_id(self):
                return "msg_summary"

            def render_ai_chat(self):
                self.rendered += 1

            def _set_ai_status(self, text):
                self.status = text

            def _ai_checkpoint(self, force=False):
                self.saved = bool(force)

        return Host()

    @staticmethod
    def _run_now(fn):
        fn()
        return None

    @staticmethod
    def _idle_now(fn, *args):
        fn(*args)
        return 0

    def test_the_tooltip_explains_the_known_context(self):
        host = self._host()
        tooltip = host._ai_context_tooltip()
        self.assertIn("100 / 1,000 tokens", tooltip)
        self.assertIn("(10%)", tooltip)
        self.assertIn("above 80%", tooltip)

    def test_auto_compaction_waits_for_an_answer(self):
        host = self._host()
        host.ai_busy = True
        host._ai_context_stats.update({
            "used": 900, "ratio": 0.9, "fraction": 0.9})
        self.assertFalse(
            host._ai_maybe_auto_compact(host._ai_context_stats))
        self.assertEqual(host.rendered, 0)

    def test_auto_compaction_waits_for_a_low_context(self):
        host = self._host()
        host._ai_context_stats.update({
            "used": 790, "ratio": 0.79, "fraction": 0.79})
        self.assertFalse(
            host._ai_maybe_auto_compact(host._ai_context_stats))
        self.assertEqual(host.rendered, 0)

    def test_an_unknown_window_says_so(self):
        host = self._host()
        host._ai_context_stats = {
            "used": 1234,
            "window": 0,
            "fraction": 0.0,
            "known": False,
        }
        tooltip = host._ai_context_tooltip()
        self.assertIn("1,234 tokens", tooltip)
        self.assertIn("does not report", tooltip)

    def test_a_finished_summary_replaces_the_conversation(self):
        host = self._host()
        source = host.ai_chat
        host._ai_compact_in_progress = True
        host._ai_finish_context_compaction(
            "The older work is summarized here.", None, 7, source, 500)
        self.assertEqual(host.rendered, 1)
        self.assertTrue(host.saved)
        self.assertTrue(host.reset)
        self.assertTrue(host.ai_chat[0]["compaction"])
        self.assertEqual(host.ai_chat[0]["id"], "msg_summary")
        self.assertEqual(host.ai_chat[1]["content"], "recent question")
        self.assertEqual(host.ai_chat[-1]["content"], "recent answer")
        self.assertIn("Compacted the conversation", host.status)

    def test_an_error_leaves_the_conversation_alone(self):
        host = self._host()
        source = host.ai_chat
        host._ai_compact_in_progress = True
        host._ai_finish_context_compaction(
            None, "network down", 7, source, 500)
        self.assertEqual(host.ai_chat, source)
        self.assertEqual(host.rendered, 0)
        self.assertIn("Could not compact", host.status)
        self.assertIn("network down", host.status)

    def test_auto_compaction_replaces_the_live_conversation(self):
        host = self._host()
        host._ai_context_stats.update({
            "used": 900, "ratio": 0.9, "fraction": 0.9})
        with mock.patch(
                "webstudio.ai.ui.context.start_daemon_thread",
                side_effect=self._run_now), mock.patch(
                    "webstudio.ai.ui.context.GLib.idle_add",
                    side_effect=self._idle_now), mock.patch(
                        "webstudio.ai.ui.context.context_module."
                        "summarize_conversation",
                        return_value="Older work summary."):
            self.assertTrue(
                host._ai_maybe_auto_compact(host._ai_context_stats))
        self.assertEqual(host.rendered, 1)
        self.assertTrue(host.ai_chat[0]["compaction"])
        self.assertIn("Older work summary.", host.ai_chat[0]["content"])
        self.assertEqual(host.ai_chat[1]["content"], "recent question")
        self.assertIn("Compacted the conversation", host.status)

    def test_the_context_update_schedules_auto_compaction(self):
        host = self._host()

        class Meter:
            def set_usage(self, used, window, fraction, known):
                pass

        host._ai_context_meter = Meter()
        host._ai_context_snapshot = lambda: (host.ai_config, [], [])
        stats = {
            "used": 900,
            "window": 1000,
            "fraction": 0.9,
            "ratio": 0.9,
            "known": True,
        }
        with mock.patch(
                "webstudio.ai.ui.context.context_module.context_usage",
                return_value=stats), mock.patch(
                    "webstudio.ai.ui.context.start_daemon_thread",
                    side_effect=self._run_now), mock.patch(
                        "webstudio.ai.ui.context.GLib.idle_add",
                        side_effect=self._idle_now), mock.patch(
                            "webstudio.ai.ui.context.context_module."
                            "summarize_conversation",
                            return_value="Older work summary."):
            host._ai_update_context_meter()
        self.assertEqual(host.rendered, 1)
        self.assertTrue(host.ai_chat[0]["compaction"])

    def test_auto_compaction_reports_a_newest_message_that_is_too_large(self):
        host = self._host()
        host.ai_chat = [{"role": "user", "content": "x " * 3000}]
        host._ai_context_stats.update({
            "used": 900, "ratio": 0.9, "fraction": 0.9})
        self.assertFalse(
            host._ai_maybe_auto_compact(host._ai_context_stats))
        self.assertIn("newest message", host.status)
        self.assertEqual(host.rendered, 0)

    def test_auto_compaction_runs_once_for_one_transcript(self):
        host = self._host()
        host._ai_context_stats.update({
            "used": 900, "ratio": 0.9, "fraction": 0.9})
        with mock.patch(
                "webstudio.ai.ui.context.start_daemon_thread",
                side_effect=self._run_now), mock.patch(
                    "webstudio.ai.ui.context.GLib.idle_add",
                    side_effect=self._idle_now), mock.patch(
                        "webstudio.ai.ui.context.context_module."
                        "summarize_conversation",
                        return_value="Older work summary.") as summarize:
            self.assertTrue(
                host._ai_maybe_auto_compact(host._ai_context_stats))
            self.assertFalse(
                host._ai_maybe_auto_compact(host._ai_context_stats))
        summarize.assert_called_once()
        self.assertEqual(host.rendered, 1)

    def test_a_missing_window_is_fetched_from_the_provider_once(self):
        host = self._host()
        host.ai_config = {
            "provider": "ollama",
            "url": "http://localhost:11434/v1",
            "model": "gemma4:e4b",
            "model_metadata": {},
        }

        class Meter:
            def __init__(self):
                self.stats = None

            def set_usage(self, used, window, fraction, known):
                self.stats = (used, window, fraction, known)

        class State:
            def __init__(self):
                self.saved = []

            def save_ai_config(self, config):
                self.saved.append(dict(config))
                return True

        meter = Meter()
        state = State()
        host._ai_context_meter = meter
        host.application_state = state
        host._ai_context_snapshot = lambda: (
            host.ai_config, [{"role": "user", "content": "hello"}], None)

        def run_now(fn):
            fn()
            return None

        def idle_now(fn, *args):
            fn(*args)
            return 0

        with mock.patch(
                "webstudio.ai.ui.context.start_daemon_thread",
                side_effect=run_now), mock.patch(
                    "webstudio.ai.ui.context.GLib.idle_add",
                    side_effect=idle_now), mock.patch(
                        "webstudio.ai.ui.context.ai_module.describe_model",
                        return_value={"context_window": 32768}) as describe:
            host._ai_update_context_meter()
        describe.assert_called_once()
        self.assertEqual(
            host.ai_config["model_metadata"]["gemma4:e4b"][
                "context_window"], 32768)
        self.assertEqual(len(state.saved), 1)
        self.assertEqual(meter.stats[1], 32768)
        self.assertTrue(meter.stats[3])


if __name__ == "__main__":
    unittest.main()


@require_gtk
class StreamingContextCostTest(unittest.TestCase):
    """A streaming tick must not measure the whole conversation again."""

    def _host(self, busy):
        from webstudio.ai.ui.context import AIContextMixin

        class Meter:
            def __init__(self):
                self.usage = []

            def set_usage(self, *args):
                self.usage.append(args)

        class Host(AIContextMixin):
            def __init__(self):
                self.ai_chat = [
                    {"role": "user", "content": "hello " * 50},
                    {"role": "assistant", "content": "a"},
                ]
                self.ai_config = {"provider": "p", "model": "m"}
                self.ai_busy = busy
                self._ai_context_meter = Meter()
                self.snapshots = 0
                self.sends = 0

            def _ai_chat_ready(self):
                return True

            def _ai_mode(self):
                return "build"

            def _ai_context_snapshot(self):
                self.snapshots += 1
                from webstudio.ai.config import normalize_config

                return (
                    normalize_config(self.ai_config),
                    [dict(entry) for entry in self.ai_chat], [])

            def _ai_update_send_button(self):
                self.sends += 1

            def _ai_schedule_auto_compact(self, stats=None):
                pass

            def _ai_request_context_window(self, config):
                pass

        return Host()

    def test_streaming_ticks_reuse_the_measured_conversation(self):
        host = self._host(busy=True)
        host._ai_update_context_meter()
        self.assertEqual(host.snapshots, 1)
        first = host._ai_context_stats["used"]
        host.ai_chat[-1]["content"] = "a" * 600
        host._ai_update_context_meter()
        host._ai_update_context_meter()
        self.assertEqual(host.snapshots, 1)
        self.assertGreater(host._ai_context_stats["used"], first + 150)

    def test_a_new_message_is_measured_in_full(self):
        host = self._host(busy=True)
        host._ai_update_context_meter()
        host.ai_chat.append({"role": "user", "content": "next"})
        host._ai_update_context_meter()
        self.assertEqual(host.snapshots, 2)

    def test_an_idle_conversation_is_always_measured_in_full(self):
        host = self._host(busy=False)
        host._ai_update_context_meter()
        host._ai_update_context_meter()
        self.assertEqual(host.snapshots, 2)

    def test_a_streamed_total_matches_a_full_measurement(self):
        host = self._host(busy=True)
        host._ai_update_context_meter()
        host.ai_chat[-1]["content"] = "b" * 900
        host._ai_update_context_meter()
        estimated = host._ai_context_stats["used"]
        host.ai_busy = False
        host._ai_update_context_meter()
        self.assertAlmostEqual(
            estimated, host._ai_context_stats["used"], delta=3)


@require_gtk
class SendButtonRowsTest(unittest.TestCase):
    def test_message_buttons_are_only_revisited_when_state_changes(self):
        from webstudio.ai.ui.chat_view import AIChatViewMixin

        class Button:
            def __init__(self):
                self.calls = 0

            def set_sensitive(self, value):
                self.calls += 1

        class Host(AIChatViewMixin):
            def __init__(self):
                self.ai_busy = False
                self.ai_chat = []
                self.ai_send_btn = None
                self.ai_rows = {}

            def _ai_chat_ready(self):
                return True

        host = Host()
        button = Button()
        host.ai_rows = {object(): {"more": button, "shown": True}}
        host._ai_update_send_button()
        host._ai_update_send_button()
        host._ai_update_send_button()
        self.assertEqual(button.calls, 1)
        host.ai_busy = True
        host._ai_update_send_button()
        self.assertEqual(button.calls, 2)
        host._ai_more_state = None
        host._ai_update_send_button()
        self.assertEqual(button.calls, 3)
