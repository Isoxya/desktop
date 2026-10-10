# -*- coding: utf-8 -*-
"""The faster redaction must give the same result as before."""

import time
import unittest

from webstudio.secrets import redaction
from webstudio.secrets.values import SecretRef, SecretStr


class RedactionTest(unittest.TestCase):
    def setUp(self):
        redaction.clear_known_secrets()
        self.addCleanup(redaction.clear_known_secrets)

    def test_known_values_and_secret_names_are_masked(self):
        redaction.remember_secret("hunter2-value")
        data = {
            "text": "the key is hunter2-value ok",
            "api_key": "visible",
            "nested": [{"password": 5, "plain": "no secret"}, "x hunter2-value"],
            "count": 3, "flag": True, "nothing": None,
        }
        out = redaction.redact_value(data)
        self.assertEqual(out["text"], "the key is *** ok")
        self.assertEqual(out["api_key"], "***")
        self.assertEqual(out["nested"][0]["password"], "***")
        self.assertEqual(out["nested"][0]["plain"], "no secret")
        self.assertEqual(out["nested"][1], "x ***")
        self.assertEqual((out["count"], out["flag"], out["nothing"]),
                         (3, True, None))
        self.assertEqual(data["text"], "the key is hunter2-value ok")

    def test_secret_objects_and_tuples_use_the_general_path(self):
        out = redaction.redact_value(
            {"a": SecretStr("s3cret"), "b": SecretRef("k"), "c": ("x", 1)})
        self.assertEqual(out, {"a": "***", "b": "***", "c": ["x", 1]})

    def test_a_secret_added_later_is_used_at_once(self):
        self.assertEqual(redaction.redact_text("abc token-9999"),
                         "abc token-9999")
        redaction.remember_secret("token-9999")
        self.assertEqual(redaction.redact_text("abc token-9999"), "abc ***")
        redaction.forget_secret("token-9999")
        self.assertEqual(redaction.redact_text("abc token-9999"),
                         "abc token-9999")

    def test_a_large_transcript_is_redacted_quickly(self):
        chat = [{"role": "tool", "name": "x", "content": "text " * 100,
                 "arguments": {"a": [1, 2, {"b": "c"}]}}
                for _ in range(2000)]
        start = time.perf_counter()
        redaction.redact_value(chat)
        self.assertLess(time.perf_counter() - start, 0.25)


if __name__ == "__main__":
    unittest.main()
