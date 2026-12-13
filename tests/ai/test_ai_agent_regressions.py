# -*- coding: utf-8 -*-
"""Anti-regression tests for the AI chat and the shared status bar."""

import ast
import unittest
from unittest.mock import patch

from tests.support import REPO_ROOT, require_gtk

from isoxya.ai import labels
from isoxya.ai import rate_limit
from isoxya.ai.retry import (
    MAX_AUTO_RETRIES, retry_config, retry_delay, retryable_error,
    should_retry,
)
from isoxya.ai.transcript_edit import message_index, truncate_messages
from isoxya.settings.destinations import DESTINATIONS
from isoxya.ui.shell.marquee import (
    MARQUEE_PAUSE, marquee_distance, marquee_offset,
)


def _function_source(relative, name):
    """The source of one method, so checks stay inside that method."""
    path = REPO_ROOT / relative
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    lines = source.splitlines()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return "\n".join(lines[node.lineno - 1:node.end_lineno])
    raise AssertionError(f"{name} not found in {relative}")


class TranscriptTruncationTest(unittest.TestCase):
    def test_delete_removes_the_message_and_everything_after_it(self):
        first = {"role": "user", "content": "one"}
        second = {"role": "assistant", "content": "two"}
        third = {"role": "user", "content": "three"}
        messages = [first, second, third]

        removed = truncate_messages(messages, second, include=True)

        self.assertEqual(removed, 2)
        self.assertEqual(messages, [first])

    def test_edit_keeps_the_message_and_removes_what_follows(self):
        first = {"role": "user", "content": "one"}
        second = {"role": "assistant", "content": "two"}
        third = {"role": "user", "content": "three"}
        messages = [first, second, third]

        removed = truncate_messages(messages, second, include=False)

        self.assertEqual(removed, 1)
        self.assertEqual(messages, [first, second])

    def test_duplicate_texts_are_not_confused(self):
        first = {"role": "user", "content": "same"}
        second = {"role": "user", "content": "same"}
        messages = [first, second]

        truncate_messages(messages, first, include=False)

        self.assertEqual(messages, [first])
        self.assertIs(message_index([first, second], second), 1)

    def test_unknown_message_changes_nothing(self):
        messages = [{"role": "user", "content": "one"}]
        self.assertEqual(truncate_messages(messages, {"role": "user"}), 0)
        self.assertEqual(len(messages), 1)


class SenderLabelTest(unittest.TestCase):
    def tearDown(self):
        labels.os_user_name.cache_clear()

    def test_user_name_comes_from_the_operating_system(self):
        with patch.object(labels, "pwd", None), \
                patch.object(labels.getpass, "getuser", return_value="alice"):
            labels.os_user_name.cache_clear()
            self.assertEqual(labels.os_user_name(), "alice")
            self.assertEqual(labels.sender_name("user"), "alice")
            self.assertEqual(labels.avatar_text("user"), "alice")

    def test_gecos_full_name_is_preferred(self):
        class Entry:
            pw_gecos = "Alice Example,,,"
            pw_name = "alice"

        with patch.object(labels, "pwd") as pwd_module, \
                patch.object(labels.os, "getuid", return_value=1000,
                             create=True):
            pwd_module.getpwuid.return_value = Entry()
            labels.os_user_name.cache_clear()
            self.assertEqual(labels.os_user_name(), "Alice Example")

    def test_fallback_user_name_is_never_empty(self):
        with patch.object(labels, "pwd", None), \
                patch.object(labels.getpass, "getuser", return_value=""):
            labels.os_user_name.cache_clear()
            self.assertEqual(labels.os_user_name(), labels.FALLBACK_USER_NAME)

    def test_tool_response_is_named_after_the_tool(self):
        message = {"role": "tool", "name": "read_file"}
        self.assertEqual(labels.sender_name("tool", message), "read_file")
        self.assertEqual(labels.tool_display_name(message), "read_file")
        self.assertEqual(
            labels.sender_name("tool", {"role": "tool"}),
            labels.TOOL_FALLBACK_NAME)

    def test_assistant_keeps_a_stable_name_and_avatar_seed(self):
        self.assertEqual(labels.sender_name("assistant"), "AI")
        self.assertEqual(labels.avatar_text("assistant"), "AI")


class RetryPolicyTest(unittest.TestCase):
    def test_transient_errors_are_retried(self):
        for text in ("connection reset", "HTTP 503", "rate limit",
                     "request timed out"):
            self.assertTrue(retryable_error(text), text)
            self.assertTrue(should_retry(text, 0), text)

    def test_permanent_errors_are_not_retried_automatically(self):
        for text in ("401 unauthorized", "unknown model",
                     "invalid tool history"):
            self.assertFalse(retryable_error(text), text)
            self.assertFalse(should_retry(text, 0), text)

    def test_retry_budget_is_finite(self):
        self.assertTrue(should_retry("timeout", MAX_AUTO_RETRIES - 1))
        self.assertFalse(should_retry("timeout", MAX_AUTO_RETRIES))

    def test_delays_grow_and_are_capped(self):
        self.assertLess(retry_delay(1), retry_delay(2))
        self.assertLessEqual(retry_delay(20), 8.0)
        self.assertGreater(retry_delay(1), 0)

    def test_retry_settings_are_read_from_the_ai_config(self):
        config = {
            "retry_attempts": 5,
            "retry_delay": 0.5,
            "retry_backoff": 3.0,
            "retry_max_delay": 4.0,
            "retry_on": "timed out, http 5*",
        }
        policy = retry_config(config)
        self.assertEqual(policy.attempts, 5)
        self.assertAlmostEqual(policy.delay_for(2), 1.5)
        self.assertLessEqual(policy.delay_for(20), 4.0)
        self.assertTrue(should_retry("request timed out", 4, config))
        self.assertFalse(should_retry("request timed out", 5, config))
        self.assertTrue(should_retry("HTTP 503 from proxy", 0, config))
        # A non-empty filter is authoritative, even for a normally
        # transient error.
        self.assertFalse(should_retry("connection reset", 0, config))

    def test_zero_retry_attempts_disables_automatic_retries(self):
        config = {"retry_attempts": 0}
        self.assertFalse(should_retry("timeout", 0, config))
        self.assertEqual(retry_config(config).attempts, 0)


class MarqueeTest(unittest.TestCase):
    def test_short_text_never_moves(self):
        self.assertEqual(marquee_distance(80, 120), 0)
        self.assertEqual(marquee_offset(10, 80, 120), 0.0)

    def test_text_waits_then_scrolls_to_the_end(self):
        text_width, view_width = 300, 100
        self.assertEqual(marquee_offset(0, text_width, view_width), 0.0)
        self.assertEqual(
            marquee_offset(MARQUEE_PAUSE - 0.01, text_width, view_width), 0.0)
        travel = 200 / 36.0
        moving = marquee_offset(
            MARQUEE_PAUSE + travel / 2, text_width, view_width)
        self.assertGreater(moving, 0)
        self.assertLess(moving, 200)
        # Just before the cycle restarts the text sits at the far end.
        end = marquee_offset(
            MARQUEE_PAUSE + travel - 0.01, text_width, view_width)
        self.assertAlmostEqual(end, 200, delta=0.5)

    def test_cycle_restarts_at_the_beginning(self):
        text_width, view_width = 300, 100
        travel = 200 / 36.0
        cycle = MARQUEE_PAUSE + travel + MARQUEE_PAUSE
        restarted = marquee_offset(cycle + 0.01, text_width, view_width)
        self.assertLess(restarted, 1.0)


class ChatViewSourceTest(unittest.TestCase):
    def test_ai_status_is_written_to_the_status_bar_not_the_chat(self):
        status = _function_source(
            "isoxya/ui/ai/chat_view.py", "_set_ai_status")
        self.assertIn("_ai_sync_status_bar", status)
        self.assertNotIn("ai_log.append", status)

    def test_retry_control_lives_in_the_ai_view(self):
        panel = (REPO_ROOT / "isoxya" / "ui" / "ai" /
                 "panel.py").read_text(encoding="utf-8")
        status_bar = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                      "status_bar.py").read_text(encoding="utf-8")
        self.assertIn("ai_resume_btn", panel)
        self.assertIn("_build_ai_resume_bar", panel)
        self.assertIn('label="Retry"', panel)
        self.assertNotIn("ai_resume_btn", status_bar)

    def test_retry_button_switches_between_retry_and_continue(self):
        source = (REPO_ROOT / "isoxya" / "ui" / "ai" /
                  "resume.py").read_text(encoding="utf-8")
        panel = (REPO_ROOT / "isoxya" / "ui" / "ai" /
                 "panel.py").read_text(encoding="utf-8")
        self.assertIn('text, icon_name = "Retry"', source)
        self.assertIn('text, icon_name = "Continue"', source)
        self.assertIn("ai_resume_label", panel)
        self.assertIn('return "retry"', source)
        self.assertIn('return "continue"', source)
        # The Continue control stays at the bottom whenever the AI is idle,
        # not only after the user pressed Stop.
        self.assertIn('if getattr(self, "ai_chat", None):', source)

    def test_resume_state_does_not_shadow_the_state_helper(self):
        source = (REPO_ROOT / "isoxya" / "ui" / "ai" /
                  "resume.py").read_text(encoding="utf-8")
        self.assertIn("def _ai_resume_kind", source)
        self.assertNotIn("self._ai_resume_kind =", source)
        self.assertIn("_ai_stopped_kind", source)

    def test_status_text_is_centred_when_it_fits(self):
        source = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                  "status_bar.py").read_text(encoding="utf-8")
        self.assertIn("host.status_label.set_xalign(0.5)", source)
        self.assertIn("host.command_status_label.set_xalign(0.5)", source)

    def test_resume_control_continues_the_saved_run(self):
        source = (REPO_ROOT / "isoxya" / "ui" / "ai" /
                  "resume.py").read_text(encoding="utf-8")
        self.assertIn("def on_ai_resume_clicked", source)
        self.assertIn("_ai_resume_interrupted()", source)
        self.assertIn("run[\"retries\"] = 0", source)

    def test_failed_runs_stay_resumable(self):
        source = (REPO_ROOT / "isoxya" / "ui" / "ai" /
                  "resume.py").read_text(encoding="utf-8")
        self.assertIn("Press Retry", source)
        # A non-retryable failure must not clear the run or its pending tools.
        start = source.index("hint = (\"Press Retry")
        before = source[max(0, start - 700):start]
        self.assertNotIn("self.ai_run = None", before)

    def test_delete_and_edit_use_truncation(self):
        editing = (REPO_ROOT / "isoxya" / "ui" / "ai" /
                   "editing.py").read_text(encoding="utf-8")
        self.assertIn("truncate_messages", editing)
        self.assertIn("include=True", editing)
        self.assertIn("include=False", editing)
        save = _function_source(
            "isoxya/ui/ai/editing.py", "on_ai_save_message")
        self.assertIn("_ai_send_request(", save)

    def test_tool_card_uses_the_tool_identity_and_starts_collapsed(self):
        card = _function_source(
            "isoxya/ui/ai/tools.py", "_build_ai_collapsed_tool")
        details = _function_source(
            "isoxya/ui/ai/tools.py", "_ai_build_tool_details")
        self.assertIn('"tool", message', card)
        self.assertIn("set_expanded(False)", card)
        self.assertIn("set_label_widget(summary)", card)
        self.assertIn('add_css_class("ai-bubble")', card)
        self.assertIn('add_css_class("ai-bubble-theirs")', card)
        self.assertIn("bubble.append(expander)", card)
        self.assertIn('self._ai_tool_section_title("Request")', details)
        self.assertIn('label="Result"', details)

    def test_readable_tools_keep_the_ai_identity(self):
        readable = _function_source(
            "isoxya/ui/ai/tools.py", "_build_ai_readable_tool")
        self.assertIn('"assistant", message', readable)
        self.assertIn('"Answer"', readable)
        tools = (REPO_ROOT / "isoxya" / "ui" / "ai" /
                 "tools.py").read_text(encoding="utf-8")
        self.assertIn(
            'READABLE_TOOL_NAMES = frozenset({"thought", "ask_user"})',
            tools)

    def test_avatars_use_a_stable_text_seed(self):
        for relative in ("isoxya/ui/ai/chat_view.py",
                         "isoxya/ui/ai/tools.py"):
            source = (REPO_ROOT / relative).read_text(encoding="utf-8")
            self.assertIn("avatar_text", source, relative)
            self.assertIn("set_text(", source, relative)

    def test_model_retries_more_than_once(self):
        source = (REPO_ROOT / "isoxya" / "ui" / "ai" /
                  "model.py").read_text(encoding="utf-8")
        self.assertIn("retry_config", source)
        self.assertIn("policy.attempts", source)

    def test_continue_preserves_the_scroll_position(self):
        source = _function_source(
            "isoxya/ui/ai/resume.py", "on_ai_resume_clicked")
        self.assertIn("_ai_capture_scroll", source)
        self.assertIn("_ai_keep_scroll", source)
        helper = _function_source(
            "isoxya/ui/ai/resume.py", "_ai_keep_scroll")
        self.assertIn("_ai_restore_scroll_value", helper)
        stream = _function_source(
            "isoxya/ui/ai/resume.py", "_ai_show_agent_text")
        self.assertIn("follow=False", stream)

    def test_status_bar_returns_to_neutral_outside_run_mode(self):
        exit_source = _function_source(
            "isoxya/ui/shell/runner.py", "_exit_run_mode")
        self.assertIn("clear_status_bar_outcome", exit_source)

    def test_command_status_returns_when_ai_is_idle(self):
        sync = _function_source(
            "isoxya/ui/shell/runner.py", "_sync_status_bar_mode")
        self.assertIn("_ai_status_text", sync)
        self.assertIn("not running and not ai_status", sync)

    def test_extensions_destination_icon_is_an_installed_adwaita_icon(self):
        icons = {item[0]: item[3] for item in DESTINATIONS}
        self.assertEqual(icons["extensions"], "application-x-addon-symbolic")
        self.assertNotIn("branch-arrow-symbolic", icons.values())


@require_gtk
class ChatStatusBarWidgetTest(unittest.TestCase):
    def test_ai_status_updates_the_status_bar_not_the_chat(self):
        from gi.repository import Gtk

        from isoxya.ui.ai.chat_view import AIChatViewMixin

        class Host(AIChatViewMixin):
            def __init__(self):
                self.status_label = Gtk.Label(label="Ready")
                self.ai_log = Gtk.ListBox()
                self.is_running = False
                self._ai_status_text = ""

            def _ai_chat_ready(self):
                return True

            def _sync_status_bar_mode(self):
                pass

            def _ai_update_resume_button(self):
                pass

        host = Host()
        host._set_ai_status("Thinking about the next step")

        self.assertEqual(
            host.status_label.get_text(),
            "Thinking about the next step")
        self.assertEqual(host.ai_log.get_first_child(), None)

    def test_status_bar_text_is_centred(self):
        from gi.repository import Gtk

        from isoxya.ui.shell.status_bar import build_run_status_bar

        class Host:
            def on_play_stop_clicked(self, _button):
                pass

            def on_pause_clicked(self, _button):
                pass

            def on_play_again_clicked(self, _button):
                pass

            def on_retry_failed_clicked(self, _button):
                pass

            def on_skip_failed_clicked(self, _button):
                pass

            def on_show_run_report_clicked(self, _button):
                pass

            def on_expand_journal_clicked(self, _button):
                pass

            def on_command_history_clicked(self, _button):
                pass

            def _debug_button(self, *_args):
                return Gtk.Button()

        host = Host()
        build_run_status_bar(host)

        self.assertEqual(host.status_label.get_xalign(), 0.5)
        self.assertEqual(host.command_status_label.get_xalign(), 0.5)
        self.assertIsNotNone(host.status_marquee)
        self.assertFalse(hasattr(host, "ai_resume_btn"))


@require_gtk
class ToolMetadataPersistenceTest(unittest.TestCase):
    def _host(self):
        from isoxya.ui.ai.model import AIModelMixin
        from isoxya.ui.ai.tools import AIToolsMixin

        class Host(AIModelMixin, AIToolsMixin):
            def __init__(self):
                self.ai_chat = []
                self._ai_run_id = 1

            def _ai_pending_tool_message(self, _call_id):
                return None

            def _ai_new_tool_call_id(self, _run_id=None):
                return "call-new"

            def _ai_tool_summary(self, _message):
                return ""

            def _add_ai_tool_message(self, _message):
                pass

            def _ai_mark_assistant_complete(self, _run_id=None):
                pass

            def _ai_set_run_status(self, _status):
                pass

            def _ai_checkpoint(self, force=False):
                pass

            def _ai_update_tool_message(self, _message):
                pass

            def _ai_now(self):
                return "12:00"

        return Host()

    def test_tool_metadata_is_saved_with_the_call(self):
        host = self._host()
        extra_content = {
            "google": {"thought_signature": "signed-thought"},
        }

        host._ai_prepare_tool_calls([{
            "id": "call-1",
            "name": "thought",
            "arguments": {"text": "look"},
            "extra_content": extra_content,
        }], run_id=1)

        self.assertEqual(host.ai_chat[0]["extra_content"], extra_content)


@require_gtk
class ScrollFollowTest(unittest.TestCase):
    def test_the_view_only_follows_text_when_it_is_near_the_bottom(self):
        from gi.repository import Gtk

        from isoxya.ui.ai.chat_view import AIChatViewMixin

        class Host(AIChatViewMixin):
            def __init__(self):
                self.ai_log_scrolled = Gtk.ScrolledWindow()
                self.ai_log_scrolled.set_child(Gtk.ListBox())

        host = Host()
        adjustment = host.ai_log_scrolled.get_vadjustment()
        adjustment.set_upper(1000)
        adjustment.set_page_size(100)

        adjustment.set_value(900)
        self.assertTrue(host._ai_view_at_bottom())

        adjustment.set_value(100)
        self.assertFalse(host._ai_view_at_bottom())


@require_gtk
class ToolResultCardTest(unittest.TestCase):
    @staticmethod
    def _labels(widget):
        from gi.repository import Gtk

        if isinstance(widget, Gtk.Label):
            yield widget.get_label()
        child = widget.get_first_child()
        while child is not None:
            yield from ToolResultCardTest._labels(child)
            child = child.get_next_sibling()

    def _host(self):
        from isoxya.ui.ai.tools import AIToolsMixin

        class Host(AIToolsMixin):
            @staticmethod
            def _ai_avatar_icon(_role):
                return "utilities-terminal-symbolic"

        return Host()

    def test_one_collapsed_card_holds_the_request_and_result(self):
        from gi.repository import Gtk

        parts = {}
        identity = self._host()._build_ai_collapsed_tool({
            "role": "tool",
            "name": "help",
            "arguments": {"id": "actions/execute"},
            "content": "[]",
            "status": "done",
            "time": "09:13",
        }, parts)
        expander = parts["expander"]

        self.assertIsInstance(expander, Gtk.Expander)
        self.assertTrue(parts["card"].has_css_class("ai-bubble"))
        self.assertTrue(parts["card"].has_css_class("ai-bubble-theirs"))
        self.assertFalse(expander.get_expanded())
        self.assertIsNotNone(parts["status"].get_parent())
        identity_labels = list(self._labels(identity))
        summary_labels = list(self._labels(expander.get_label_widget()))
        body_labels = list(self._labels(expander.get_child()))
        self.assertIn("help", identity_labels)
        self.assertNotIn("AI", identity_labels)
        self.assertIn("Command help actions/execute", summary_labels)
        self.assertIn("Request", body_labels)
        self.assertIn("Result", body_labels)
        self.assertIn("[]", body_labels)

    def test_read_only_batch_calls_share_one_bubble(self):
        from gi.repository import Gtk

        host = self._host()
        host.ai_tool_parts = {}
        parts = {}
        first = {
            "role": "tool",
            "id": "a2",
            "batch": "7:a2",
            "name": "inspect",
            "arguments": {"kind": "action", "id": "a2"},
            "content": "first",
            "status": "done",
            "time": "09:13",
        }
        second = {
            **first,
            "id": "a3",
            "arguments": {"kind": "action", "id": "a3"},
            "content": "second",
        }
        identity = host._build_ai_batch_tool(first, parts)
        host._add_batch_entry(parts, first)
        host._add_batch_entry(parts, second)

        self.assertTrue(parts["card"].has_css_class("ai-tool-batch"))
        self.assertEqual(len(parts["messages"]), 2)
        entries = []
        child = parts["sub_box"].get_first_child()
        while child is not None:
            entries.append(child)
            child = child.get_next_sibling()
        self.assertEqual(len(entries), 2)
        self.assertTrue(all(isinstance(entry, Gtk.Expander)
                            for entry in entries))
        self.assertIn("inspect", list(self._labels(identity)))

    def test_an_approval_opens_the_collapsed_card(self):
        from isoxya.ui.ai.tools import AIToolsMixin

        class Host(AIToolsMixin):
            AI_TOOL_STATUS = {"done": "Done", "awaiting_approval": "Waiting"}

            @staticmethod
            def _ai_avatar_icon(_role):
                return "utilities-terminal-symbolic"

            def _ai_chat_ready(self):
                return True

            def _ai_row_for_message(self, _message):
                return self.parts

        host = Host()
        message = {
            "role": "tool",
            "name": "run_command",
            "arguments": {"commands": ["actions/add\\Open_URL"]},
            "content": "",
            "status": "done",
            "time": "09:13",
        }
        host.parts = {"kind": "tool"}
        host._build_ai_collapsed_tool(message, host.parts)
        expander = host.parts["expander"]
        self.assertFalse(expander.get_expanded())

        message["status"] = "awaiting_approval"
        host._ai_update_tool_message(message)
        self.assertTrue(expander.get_expanded())
        self.assertTrue(host.parts["actions"].get_visible())

    def test_readable_tools_keep_the_ai_identity(self):
        for name, summary in (("thought", "check the page"),
                              ("ask_user", "Which account?")):
            parts = {}
            body = self._host()._build_ai_readable_tool({
                "role": "tool",
                "name": name,
                "summary": summary,
                "arguments": {},
                "content": "",
                "status": "done",
                "time": "09:13",
            }, parts)
            labels = list(self._labels(body))
            self.assertIn("AI", labels)
            self.assertIn(summary, labels)
            self.assertNotIn(name, labels)


@require_gtk
class ModelMetadataSettingsTest(unittest.TestCase):
    def test_selecting_a_model_applies_the_provider_limits(self):
        from isoxya.ai.config import normalize_config
        from isoxya.ui.settings.forms.ai_provider import AISettingsDialog

        config = normalize_config({
            "provider": "ollama",
            "model": "old-model",
            "available_models": ["old-model", "new-model"],
            "model_metadata": {
                "new-model": {
                    "max_output_tokens": 4096,
                    "temperature": 0.3,
                    "top_p": 0.8,
                    "top_k": 20,
                },
            },
        })
        dialog = AISettingsDialog(None, config, lambda *_args: True)
        dialog.model_row.set_selected(
            dialog._model_names.index("new-model"))

        self.assertEqual(int(dialog.num_predict_row.get_value()), 4096)
        self.assertAlmostEqual(dialog.temperature_row.get_value(), 0.3)
        self.assertAlmostEqual(dialog.top_p_row.get_value(), 0.8)
        self.assertFalse(dialog.top_k_row.get_visible())
        saved = dialog._collect_config()
        self.assertEqual(saved["model_metadata"]["new-model"][
            "max_output_tokens"], 4096)


@require_gtk
class ModelRateLimitTest(unittest.TestCase):
    def setUp(self):
        rate_limit.reset_limiters()

    def tearDown(self):
        rate_limit.reset_limiters()

    def test_each_model_request_records_its_conversation_cost(self):
        from isoxya.ui.ai.model import AIModelMixin

        class Host(AIModelMixin):
            def _ai_take_pending_user_messages(self):
                return []

            def _ai_start_model_wait_status(self, *_args):
                return False

            def _set_ai_status(self, *_args):
                return False

        config = {
            "provider": "groq",
            "model": "test-model",
            "url": "https://example.test",
            "max_tokens_per_minute": 1_000_000,
            "num_predict": 100,
        }
        messages = [{"role": "user", "content": "hello"}]
        with patch(
                "isoxya.ai.client.stream_chat",
                return_value={
                    "content": "hi",
                    "usage": {"total_tokens": 50},
                }):
            result = Host()._ai_call_model(
                config, messages, None, lambda _piece, _whole: None,
                lambda: False)

        self.assertEqual(result["content"], "hi")
        self.assertGreater(rate_limit.limiter_for(config).used(), 0)

    def test_a_too_large_request_shrinks_the_answer_and_retries(self):
        from isoxya.ui.ai.model import AIModelMixin

        class Host(AIModelMixin):
            def _ai_take_pending_user_messages(self):
                return []

            def _ai_start_model_wait_status(self, *_args):
                return False

            def _set_ai_status(self, *_args):
                return False

        config = {
            "provider": "groq",
            "model": "qwen/qwen3.8-27b",
            "url": "https://api.groq.com/openai/v1",
            "max_tokens_per_minute": 0,
            "num_predict": 16383,
        }
        seen = []

        def fake_stream(cfg, messages, tools=None, on_chunk=None,
                        should_stop=None):
            seen.append(cfg.get("num_predict"))
            if len(seen) == 1:
                raise RuntimeError(
                    "HTTP 413 Request Entity Too Large: Request too large "
                    "for model qwen/qwen3.8-27b on tokens per minute (TPM): "
                    "Limit 8000, Requested 18890")
            return {"content": "ok", "usage": {"total_tokens": 100}}

        messages = [{"role": "user", "content": "hello"}]
        with patch("isoxya.ai.client.stream_chat", side_effect=fake_stream):
            result = Host()._ai_call_model(
                config, messages, None, lambda _piece, _whole: None,
                lambda: False)

        self.assertEqual(result["content"], "ok")
        self.assertEqual(seen[0], 16383)
        self.assertLess(seen[1], seen[0])
        self.assertLessEqual(seen[1], 8000)
        self.assertEqual(
            rate_limit.effective_tokens_per_minute(config), 8000)
        self.assertEqual(rate_limit.learned_max_tokens(config), seen[1])


@require_gtk
class QueuedUserMessageTest(unittest.TestCase):
    def _host(self, pending):
        from isoxya.ui.ai.model import AIModelMixin

        class Host(AIModelMixin):
            def __init__(self):
                self.pending = list(pending)

            def _ai_take_pending_user_messages(self):
                entries = self.pending
                self.pending = []
                return entries

            def _ai_start_model_wait_status(self, *_args):
                return False

            def _set_ai_status(self, *_args):
                return False

        return Host()

    def _config(self):
        return {
            "provider": "groq",
            "model": "test-model",
            "url": "https://example.test",
            "max_tokens_per_minute": 0,
            "num_predict": 100,
        }

    def test_a_working_message_is_delivered_with_a_priority_marker(self):
        from isoxya.ai.agent.prompts import MID_RUN_USER_PREFIX

        host = self._host([{
            "role": "user",
            "content": "img.x15mokao.x1ga7v0g is the selector",
        }])
        messages = [{"role": "user", "content": "start"}]
        seen = []

        def fake_stream(cfg, stream_messages, tools=None, on_chunk=None,
                        should_stop=None):
            seen.extend(stream_messages)
            return {"content": "ok", "usage": {"total_tokens": 1}}

        with patch("isoxya.ai.client.stream_chat", side_effect=fake_stream):
            host._ai_call_model(
                self._config(), messages, [{"type": "function"}],
                lambda _piece, _whole: None, lambda: False)

        delivered = [message for message in seen
                     if message.get("role") == "user"
                     and "img.x15mokao" in message.get("content", "")]
        self.assertEqual(len(delivered), 1)
        self.assertTrue(
            delivered[0]["content"].startswith(MID_RUN_USER_PREFIX))
        self.assertEqual(host.pending, [])

    def test_the_final_step_leaves_a_working_message_for_a_new_turn(self):
        host = self._host([{"role": "user", "content": "use this selector"}])
        messages = [{"role": "user", "content": "start"}]
        seen = []

        def fake_stream(cfg, stream_messages, tools=None, on_chunk=None,
                        should_stop=None):
            seen.extend(stream_messages)
            return {"content": "summary", "usage": {"total_tokens": 1}}

        with patch("isoxya.ai.client.stream_chat", side_effect=fake_stream):
            host._ai_call_model(
                self._config(), messages, [],
                lambda _piece, _whole: None, lambda: False)

        self.assertFalse(any(
            "use this selector" in message.get("content", "")
            for message in seen))
        self.assertEqual(len(host.pending), 1)


@require_gtk
class RetryButtonWidgetTest(unittest.TestCase):
    def _host(self):
        from gi.repository import Gtk

        from isoxya.ui.ai.resume import AIResumeMixin

        class Host(AIResumeMixin):
            def __init__(self):
                self.ai_busy = False
                self.ai_run = None
                self.ai_chat = [{"role": "assistant", "content": "done"}]
                self._ai_retry_pending = False
                self._ai_stopped_kind = None
                self.ai_resume_btn = Gtk.Button()
                self.ai_resume_label = Gtk.Label(label="Retry")
                self.ai_resume_icon = Gtk.Image()
                self.ai_resume_bar = Gtk.Box()
                self.ai_log = Gtk.ListBox()
                self.ai_resume_row = Gtk.ListBoxRow()
                self.ai_status_row = None

        return Host()

    def test_idle_conversation_shows_continue(self):
        host = self._host()
        host._ai_update_resume_button()

        self.assertTrue(host.ai_resume_bar.get_visible())
        self.assertTrue(host.ai_resume_btn.get_visible())
        self.assertEqual(host.ai_resume_label.get_text(), "Continue")
        self.assertIs(host.ai_resume_row.get_parent(), host.ai_log)
        self.assertIsNone(host.ai_resume_row.get_next_sibling())

    def test_failed_run_shows_retry(self):
        host = self._host()
        host.ai_run = {"active": True, "cancelled": False, "status": "error"}

        host._ai_update_resume_button()

        self.assertEqual(host.ai_resume_label.get_text(), "Retry")
        self.assertTrue(host.ai_resume_btn.get_visible())

    def test_the_button_stays_at_the_bottom_of_the_log(self):
        from gi.repository import Gtk

        from isoxya.ui.ai.chat_view import AIChatViewMixin

        host = self._host()
        host._ai_update_resume_button()
        message_row = Gtk.ListBoxRow()
        host.ai_log.append(message_row)

        AIChatViewMixin._ai_keep_status_last(host)

        self.assertIs(host.ai_resume_row.get_next_sibling(), None)
        self.assertIs(host.ai_log.get_last_child(), host.ai_resume_row)
        self.assertIsNot(host.ai_log.get_last_child(), message_row)

    def test_hiding_removes_the_button_from_the_conversation(self):
        host = self._host()
        host._ai_update_resume_button()
        host.ai_busy = True

        host._ai_update_resume_button()

        self.assertIsNone(host.ai_resume_row.get_parent())
        self.assertFalse(host.ai_resume_btn.get_visible())

    def test_the_scroll_position_can_be_restored(self):
        from gi.repository import Gtk

        host = self._host()
        adjustment = Gtk.Adjustment(
            value=0, lower=0, upper=1000,
            step_increment=1, page_increment=10, page_size=100)

        host._ai_restore_scroll_value(adjustment, 420)

        self.assertEqual(adjustment.get_value(), 420)

    def test_button_hides_while_the_ai_is_working(self):
        host = self._host()
        host.ai_busy = True

        host._ai_update_resume_button()

        self.assertFalse(host.ai_resume_btn.get_visible())
        self.assertFalse(host.ai_resume_bar.get_visible())


if __name__ == "__main__":
    unittest.main()