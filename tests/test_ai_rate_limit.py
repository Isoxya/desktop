# -*- coding: utf-8 -*-
"""The tokens-per-minute limiter and the round-delay setting."""

import unittest

from webstudio.ai import rate_limit
from webstudio.ai.config import normalize_config


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class TokenEstimateTest(unittest.TestCase):
    def test_estimates_are_conservative_and_never_zero_for_content(self):
        self.assertEqual(rate_limit.estimate_tokens(""), 0)
        self.assertGreaterEqual(rate_limit.estimate_tokens("hello"), 1)
        text = "x" * 300
        self.assertGreaterEqual(rate_limit.estimate_tokens(text), 100)

    def test_provider_usage_maps_to_the_shared_keys(self):
        from webstudio.ai.providers.openai import _openai_token_usage

        self.assertEqual(
            _openai_token_usage({
                "prompt_tokens": 20,
                "completion_tokens": 5,
                "total_tokens": 25,
            }),
            {"prompt_tokens": 20, "completion_tokens": 5,
             "total_tokens": 25})
        self.assertEqual(_openai_token_usage(None), {})

    def test_prompt_estimate_includes_messages_and_tools(self):
        messages = [{"role": "user", "content": "hello"}]
        plain = rate_limit.request_tokens(messages, None)
        with_tools = rate_limit.request_tokens(
            messages, [{"type": "function", "function": {"name": "read"}}])
        self.assertGreater(with_tools, plain)

    def test_request_cost_reserves_the_configured_answer_size(self):
        messages = [{"role": "user", "content": "hello"}]
        small = rate_limit.request_cost(
            {"num_predict": 100}, messages, None)
        large = rate_limit.request_cost(
            {"num_predict": 1000}, messages, None)
        self.assertGreater(large, small)

    def test_provider_usage_is_preferred_for_the_recorded_cost(self):
        messages = [{"role": "user", "content": "hello"}]
        result = {
            "content": "hi",
            "usage": {"total_tokens": 5000},
        }
        self.assertEqual(
            rate_limit.result_tokens(messages, None, result), 5000)

    def test_result_cost_falls_back_to_an_output_estimate(self):
        messages = [{"role": "user", "content": "hello"}]
        result = {"content": "a long answer " * 50}
        cost = rate_limit.result_tokens(messages, None, result)
        self.assertGreater(
            cost, rate_limit.request_tokens(messages, None))


class TokenWindowTest(unittest.TestCase):
    def setUp(self):
        rate_limit.reset_limiters()
        self.clock = FakeClock()
        self.limiter = rate_limit.TokenRateLimiter(clock=self.clock)

    def test_a_request_that_fits_does_not_wait(self):
        self.limiter.record(400)
        self.assertEqual(self.limiter.wait_time(500, 1000), 0.0)

    def test_a_full_window_waits_for_the_oldest_usage_to_expire(self):
        self.limiter.record(700)
        self.clock.now += 10
        self.limiter.record(200)
        # 900 used; 300 more would exceed 1000, so 200 old tokens must age
        # out.  The oldest event expires 60 seconds after it was recorded.
        self.assertAlmostEqual(self.limiter.wait_time(300, 1000), 50.0)

    def test_usage_disappears_after_the_window(self):
        self.limiter.record(1000)
        self.assertEqual(self.limiter.used(), 1000)
        self.clock.now += 61
        self.assertEqual(self.limiter.used(), 0)
        self.assertEqual(self.limiter.wait_time(1000, 1000), 0.0)

    def test_the_wait_ends_when_the_budget_frees_up(self):
        self.limiter.record(900)
        waits = []

        def sleep(seconds):
            waits.append(seconds)
            self.clock.now += seconds

        self.assertTrue(self.limiter.wait(200, 1000, sleep=sleep))
        self.assertGreater(sum(waits), 0)

    def test_stop_interrupts_the_wait(self):
        self.limiter.record(1000)
        self.assertFalse(
            self.limiter.wait(200, 1000, should_stop=lambda: True))

    def test_zero_limit_disables_waiting(self):
        self.limiter.record(1000)
        self.assertEqual(self.limiter.wait_time(1000, 0), 0.0)
        self.assertEqual(
            rate_limit.max_tokens_per_minute({"max_tokens_per_minute": 0}),
            0)

    def test_limiters_are_shared_per_provider_model_and_url(self):
        first = rate_limit.limiter_for({
            "provider": "groq", "model": "m", "url": "u"})
        second = rate_limit.limiter_for({
            "provider": "groq", "model": "m", "url": "u"})
        other = rate_limit.limiter_for({
            "provider": "groq", "model": "other", "url": "u"})
        self.assertIs(first, second)
        self.assertIsNot(first, other)


class RateLimitConfigTest(unittest.TestCase):
    def test_max_tokens_per_minute_is_normalized(self):
        self.assertEqual(
            normalize_config(
                {"max_tokens_per_minute": "6000"}
            )["max_tokens_per_minute"],
            6000)
        self.assertEqual(
            normalize_config(
                {"max_tokens_per_minute": "-10"}
            )["max_tokens_per_minute"],
            0)
        self.assertEqual(
            normalize_config(
                {"max_tokens_per_minute": "not-a-number"}
            )["max_tokens_per_minute"],
            0)
        self.assertEqual(
            normalize_config({})["max_tokens_per_minute"], 0)


class RequestTooLargeTest(unittest.TestCase):
    def setUp(self):
        rate_limit.reset_limiters()

    def tearDown(self):
        rate_limit.reset_limiters()

    def test_reads_the_limit_and_requested_size_from_a_groq_413(self):
        message = (
            "HTTP 413 Request Entity Too Large: Request too large for model "
            "qwen/qwen3.8-27b on tokens per minute (TPM): Limit 8,000, "
            "Requested 18,890. Please reduce your message size and try again.")
        parsed = rate_limit.parse_request_too_large(message)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["limit"], 8000)
        self.assertEqual(parsed["requested"], 18890)

    def test_unrelated_413_errors_are_not_misread(self):
        self.assertIsNone(
            rate_limit.parse_request_too_large("HTTP 413 body too large"))
        self.assertIsNone(rate_limit.parse_request_too_large("timeout"))

    def test_the_provider_http_error_keeps_the_size_details(self):
        import io
        import json
        import urllib.error

        from webstudio.ai.providers.base import _http_error_message

        body = json.dumps({
            "error": {
                "message": (
                    "Request too large for model qwen/qwen3.8-27b on "
                    "tokens per minute (TPM): Limit 8000, "
                    "Requested 18890."),
                "type": "tokens",
            },
        }).encode("utf-8")
        error = urllib.error.HTTPError(
            "https://api.groq.com/openai/v1/chat/completions",
            413, "Request Entity Too Large", {}, io.BytesIO(body))
        try:
            parsed = rate_limit.parse_request_too_large(
                _http_error_message(error))
        finally:
            error.close()
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["limit"], 8000)
        self.assertEqual(parsed["requested"], 18890)

    def test_the_answer_limit_shrinks_to_fit_the_reported_request(self):
        message = (
            "Request too large for model m on tokens per minute (TPM): "
            "Limit 8000, Requested 18890")
        config = {"num_predict": 16383}
        fit = rate_limit.fit_after_request_too_large(config, message)
        self.assertEqual(fit[0], 8000)
        self.assertGreater(fit[1], 0)
        self.assertLess(fit[1], 16383)
        self.assertLessEqual(fit[1] + (18890 - 16383), 8000)

    def test_a_request_without_a_sent_answer_limit_still_fits(self):
        message = (
            "Request too large for model m on tokens per minute (TPM): "
            "Limit 8000, Requested 6000")
        fit = rate_limit.fit_after_request_too_large(
            {"num_predict": -1}, message)
        self.assertEqual(fit[0], 8000)
        self.assertLessEqual(fit[1] + 6000, 8000)

    def test_learned_limits_are_used_when_the_setting_is_zero(self):
        config = {
            "provider": "groq",
            "model": "qwen/qwen3.8-27b",
            "url": "https://api.groq.com/openai/v1",
            "max_tokens_per_minute": 0,
        }
        self.assertEqual(rate_limit.effective_tokens_per_minute(config), 0)
        rate_limit.remember_request_fit(config, 8000, 5333)
        self.assertEqual(rate_limit.effective_tokens_per_minute(config), 8000)
        self.assertEqual(rate_limit.learned_max_tokens(config), 5333)
        rate_limit.reset_limiters()
        self.assertEqual(rate_limit.effective_tokens_per_minute(config), 0)

    def test_prompt_estimate_can_choose_a_safe_answer_limit(self):
        messages = [{"role": "user", "content": "hello"}]
        fitted = rate_limit.fit_completion_to_budget(
            {"num_predict": 16383}, messages, None, 8000)
        self.assertGreater(fitted, 0)
        self.assertLess(fitted, 16383)


class ModelMetadataTest(unittest.TestCase):
    def test_openai_catalog_keeps_context_and_answer_limits(self):
        from webstudio.ai.providers.openai import (
            _openai_model_catalog_from_payload,
        )

        catalog = _openai_model_catalog_from_payload({
            "data": [{
                "id": "qwen/qwen3.8-27b",
                "name": "Qwen 3.8",
                "context_window": 131072,
                "max_completion_tokens": 16384,
                "active": True,
            }],
        })
        self.assertEqual(catalog[0]["id"], "qwen/qwen3.8-27b")
        self.assertEqual(catalog[0]["context_window"], 131072)
        self.assertEqual(catalog[0]["max_output_tokens"], 16384)
        self.assertTrue(catalog[0]["active"])

    def test_model_metadata_is_normalized_and_clamped(self):
        config = normalize_config({
            "model_metadata": {
                "m": {
                    "context_window": "8192",
                    "max_output_tokens": "4096",
                    "temperature": "0.4",
                    "top_k": "40",
                    "active": True,
                    "unexpected": "kept out",
                },
            },
        })
        metadata = config["model_metadata"]["m"]
        self.assertEqual(metadata["context_window"], 8192)
        self.assertEqual(metadata["max_output_tokens"], 4096)
        self.assertEqual(metadata["temperature"], 0.4)
        self.assertEqual(metadata["top_k"], 40)
        self.assertTrue(metadata["active"])
        self.assertNotIn("unexpected", metadata)


if __name__ == "__main__":
    unittest.main()
