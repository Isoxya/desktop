# -*- coding: utf-8 -*-
"""The fast inline scanner must render exactly like the character loop."""

import random
import re
import unittest
from unittest import mock

from webstudio.ai.ui import markdown


ALPHABET = list("ab c.,\n") + [
    "\\", "`", "!", "[", "]", "(", ")", "<", ">", "&", "*", "_", "~",
    "http://x.io/a", "https://e.com", "www.s.org", "HTTP", "``", "**",
    "__", "~~", "***", "[a](http://b.c)", "![i](u)", "<http://a.b>",
]


def render_per_character(text):
    """The reference: treat every character as a possible marker."""
    with mock.patch.object(markdown, "_SPECIAL_RE", re.compile(r"(?s).")):
        return markdown._inline(text)


class FastScanTest(unittest.TestCase):
    def test_random_markdown_renders_like_the_character_loop(self):
        generator = random.Random(1234)
        for _ in range(4000):
            text = "".join(
                generator.choice(ALPHABET)
                for _ in range(generator.randint(0, 24)))
            self.assertEqual(
                markdown._inline(text), render_per_character(text),
                repr(text))

    def test_plain_text_and_entities_are_unchanged(self):
        self.assertEqual(markdown._inline("a < b & c > d"),
                         "a &lt; b &amp; c &gt; d")
        self.assertEqual(markdown._inline("plain words only"),
                         "plain words only")

    def test_a_long_plain_paragraph_is_fast(self):
        import time

        text = "word " * 4000
        start = time.perf_counter()
        markdown._inline(text)
        self.assertLess(time.perf_counter() - start, 0.05)


if __name__ == "__main__":
    unittest.main()
