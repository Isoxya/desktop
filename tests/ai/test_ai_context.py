# -*- coding: utf-8 -*-
"""Context measurement and conversation compaction."""

import unittest
from unittest import mock

from isoxya.ai import context
from isoxya.ai.client import build_agent_messages


class ContextWindowTest(unittest.TestCase):
    def test_the_selected_models_context_window_is_used(self):
        config = {
            "model": "large",
            "model_metadata": {
                "large": {"context_window": 131072},
                "small": {"context_window": 8192},
            },
        }
        self.assertEqual(context.context_window(config), 131072)

    def test_a_model_without_published_metadata_has_no_window(self):
        config = {"model": "local", "model_metadata": {}}
        self.assertEqual(context.context_window(config), 0)

    def test_usage_reports_the_known_window_and_a_clamped_fraction(self):
        messages = [{"role": "user", "content": "x" * 3000}]
        config = {
            "model": "large",
            "model_metadata": {"large": {"context_window": 100}},
        }
        usage = context.context_usage(messages, None, config)
        self.assertTrue(usage["known"])
        self.assertEqual(usage["window"], 100)
        self.assertGreater(usage["used"], 100)
        self.assertEqual(usage["fraction"], 1.0)
        self.assertGreater(usage["ratio"], 1.0)

    def test_usage_is_unknown_without_a_context_window(self):
        usage = context.context_usage(
            [{"role": "user", "content": "hello"}], None, {"model": "local"})
        self.assertFalse(usage["known"])
        self.assertEqual(usage["window"], 0)
        self.assertEqual(usage["fraction"], 0.0)

    def test_the_recent_keep_budget_follows_the_context_window(self):
        self.assertEqual(
            context.keep_tokens_for({
                "model": "m",
                "model_metadata": {"m": {"context_window": 100000}},
            }),
            context.DEFAULT_KEEP_TOKENS)
        self.assertEqual(
            context.keep_tokens_for({
                "model": "m",
                "model_metadata": {"m": {"context_window": 10000}},
            }),
            3000)
        self.assertEqual(context.keep_tokens_for({"model": "local"}),
                         context.UNKNOWN_KEEP_TOKENS)


class SplitForCompactionTest(unittest.TestCase):
    def _chat(self):
        return [
            {"role": "user", "content": "old question"},
            {"role": "assistant", "content": "old answer"},
            {"role": "tool", "name": "old_tool", "content": "old result",
             "status": "done"},
            {"role": "user", "content": "recent question"},
            {"role": "assistant", "content": "recent answer"},
            {"role": "tool", "name": "recent_tool", "content": "recent result",
             "status": "done"},
        ]

    def test_a_short_keep_budget_keeps_the_whole_newest_turn(self):
        older, recent = context.split_for_compaction(
            self._chat(), keep_tokens=0)
        self.assertEqual([entry["role"] for entry in recent],
                         ["user", "assistant", "tool"])
        self.assertEqual(recent[0]["content"], "recent question")
        self.assertEqual([entry["role"] for entry in older],
                         ["user", "assistant", "tool"])

    def test_a_large_keep_budget_keeps_everything(self):
        older, recent = context.split_for_compaction(
            self._chat(), keep_tokens=100000)
        self.assertEqual(older, [])
        self.assertEqual(recent, self._chat())

    def test_an_empty_conversation_has_nothing_to_split(self):
        self.assertEqual(context.split_for_compaction([], 100), ([], []))


class TranscriptTest(unittest.TestCase):
    def test_tool_arguments_and_results_are_in_the_transcript(self):
        chat = [{
            "role": "tool",
            "name": "set_variable",
            "arguments": {"path": "count", "value": 3},
            "content": "count is now 3",
            "status": "done",
        }]
        text = context.transcript_for_summary(chat, 1000)
        self.assertIn("Tool: set_variable", text)
        self.assertIn('"path": "count"', text)
        self.assertIn("count is now 3", text)

    def test_the_oldest_entries_are_left_out_when_the_request_is_too_large(self):
        chat = [
            {"role": "user", "content": "OLD " * 1000},
            {"role": "user", "content": "NEW " * 1000},
        ]
        text = context.transcript_for_summary(chat, 20)
        self.assertIn("Earlier messages were left out", text)
        self.assertNotIn("OLD " * 5, text)
        self.assertIn("NEW", text)

    def test_the_objective_and_the_newest_messages_survive_truncation(self):
        chat = [
            {"role": "user", "content": "OBJECTIVE: build a login flow."},
            {"role": "assistant", "content": "MIDDLE " * 2000},
            {"role": "user", "content": "NEXT: run the login test."},
        ]
        text = context.transcript_for_summary(chat, 300)
        self.assertIn("OBJECTIVE: build a login flow.", text)
        self.assertIn("NEXT: run the login test.", text)
        self.assertNotIn("MIDDLE " * 5, text)
        self.assertIn("Earlier messages were left out", text)


class SummarizeConversationTest(unittest.TestCase):
    def _chat(self):
        return [
            {"role": "user", "content": "old question " * 500},
            {"role": "assistant", "content": "old answer " * 500},
            {"role": "user", "content": "recent question"},
            {"role": "assistant", "content": "recent answer"},
        ]

    def test_only_the_older_part_is_sent_to_the_summarizer(self):
        seen = {}

        def fake_stream(config, messages, **kwargs):
            seen["messages"] = messages
            return {"content": "A short summary."}

        with mock.patch(
                "isoxya.ai.rate_limit.effective_tokens_per_minute",
                return_value=0), mock.patch(
                    "isoxya.ai.client.stream_chat", side_effect=fake_stream):
            summary = context.summarize_conversation(
                {"provider": "openai", "model": "m"},
                self._chat(),
                keep_tokens=500,
            )
        self.assertEqual(summary, "A short summary.")
        sent = seen["messages"][1]["content"]
        self.assertIn("old question", sent)
        self.assertIn("old answer", sent)
        self.assertNotIn("recent question", sent)
        self.assertNotIn("recent answer", sent)

    def test_a_conversation_that_already_fits_is_not_summarized(self):
        with mock.patch("isoxya.ai.client.stream_chat") as stream:
            with self.assertRaises(context.CompactionNotNeeded):
                context.summarize_conversation(
                    {"provider": "openai", "model": "m"},
                    [{"role": "user", "content": "hi"}],
                    keep_tokens=15000,
                )
        stream.assert_not_called()



class SummaryRequestTest(unittest.TestCase):
    def test_the_summary_request_reserves_output_inside_the_context(self):
        config = {
            "provider": "openai",
            "model": "m",
            "model_metadata": {"m": {"context_window": 8192}},
        }
        call_config, messages = context.summary_request(
            config, [{"role": "user", "content": "hello"}])
        self.assertEqual(call_config["num_predict"], 2048)
        self.assertEqual(messages[0]["role"], "system")
        self.assertEqual(messages[1]["role"], "user")
        self.assertIn("Conversation to summarize", messages[1]["content"])

    def test_an_unknown_window_still_makes_a_bounded_request(self):
        call_config, messages = context.summary_request(
            {"provider": "openai", "model": "local"},
            [{"role": "user", "content": "hello"}])
        self.assertEqual(call_config["num_predict"], 2048)
        self.assertTrue(messages[1]["content"])

    def test_the_models_output_limit_is_respected(self):
        call_config, _messages = context.summary_request(
            {
                "provider": "openai",
                "model": "m",
                "model_metadata": {
                    "m": {"context_window": 8192, "max_output_tokens": 900},
                },
            },
            [{"role": "user", "content": "hello"}])
        self.assertEqual(call_config["num_predict"], 900)

    def test_an_empty_conversation_is_not_sent(self):
        with self.assertRaises(RuntimeError):
            context.summary_request(
                {"provider": "openai", "model": "m"}, [])


class SummaryMessageTest(unittest.TestCase):
    def test_the_summary_is_marked_and_read_as_user_context(self):
        message = context.summary_message(
            "The task was to build a flow.", "10:00", "msg_1")
        self.assertTrue(message["compaction"])
        self.assertEqual(message["id"], "msg_1")
        self.assertTrue(message["content"].startswith("## Conversation summary"))

        messages = build_agent_messages([
            message,
            {"role": "user", "content": "continue"},
        ])
        self.assertEqual(messages[0]["role"], "user")
        self.assertIn("The task was to build a flow.", messages[0]["content"])
        self.assertEqual(messages[1]["content"], "continue")

    def test_compacted_chat_keeps_the_recent_turn(self):
        chat = [
            {"role": "user", "content": "old question"},
            {"role": "assistant", "content": "old answer"},
            {"role": "user", "content": "recent question"},
            {"role": "assistant", "content": "recent answer"},
        ]
        compacted, recent = context.compacted_chat(
            "A summary.", chat, keep_tokens=0,
            when="10:00", message_id="msg_1")
        self.assertEqual(compacted[0]["id"], "msg_1")
        self.assertEqual([entry["content"] for entry in recent],
                         ["recent question", "recent answer"])
        self.assertTrue(compacted[1]["pinned_request"])
        self.assertEqual(compacted[1]["content"], "old question")
        self.assertEqual(compacted[2:], recent)

    def test_compaction_pins_the_first_request_through_repeated_compaction(self):
        chat = [
            {"role": "user",
             "content": "Use only Open_URL and Type_Text; do not ask for keys."},
            {"role": "assistant", "content": "Understood."},
            {"role": "user", "content": "Build the login flow."},
            {"role": "assistant", "content": "Working."},
        ]
        compacted, _recent = context.compacted_chat(
            "A summary.", chat, keep_tokens=0)
        self.assertTrue(compacted[1]["pinned_request"])
        self.assertEqual(
            compacted[1]["content"],
            "Use only Open_URL and Type_Text; do not ask for keys.")

        compacted_again, _recent = context.compacted_chat(
            "Another summary.", compacted, keep_tokens=0)
        pinned = [
            entry for entry in compacted_again
            if entry.get("pinned_request")
        ]
        self.assertEqual(len(pinned), 1)
        self.assertEqual(
            pinned[0]["content"],
            "Use only Open_URL and Type_Text; do not ask for keys.")


if __name__ == "__main__":
    unittest.main()
