# -*- coding: utf-8 -*-
"""The eyedropper must paint and clear the same highlight class."""

import re
import unittest

from isoxya.ui.browser.frame_scripts import (
    FRAME_SCRIPT,
    HIGHLIGHT_CLASS,
    apply_mode_js,
)


class FrameHighlightTest(unittest.TestCase):
    def test_every_highlight_use_shares_one_token(self):
        self.assertEqual(HIGHLIGHT_CLASS, "isoxya-highlight")
        self.assertNotIn("__ISOXYA_HIGHLIGHT_CLASS__", FRAME_SCRIPT)
        self.assertNotIn(".isy-highlight", FRAME_SCRIPT)
        self.assertEqual(
            FRAME_SCRIPT.count("'" + HIGHLIGHT_CLASS + "'"), 1,
            "the class literal should only appear in its declaration")

        self.assertIn(
            "var highlightClass = '" + HIGHLIGHT_CLASS + "';", FRAME_SCRIPT)
        self.assertIn(
            "style.textContent = '.' + highlightClass", FRAME_SCRIPT)
        self.assertIn(
            "querySelectorAll('.' + highlightClass)", FRAME_SCRIPT)

        mutations = re.findall(
            r"classList\.(?:add|remove)\(([^)]*)\)", FRAME_SCRIPT)
        self.assertTrue(mutations)
        self.assertEqual(set(mutations), {"highlightClass"})

    def test_the_mode_script_carries_the_resolved_class(self):
        script = apply_mode_js(False, True)
        self.assertIn("'" + HIGHLIGHT_CLASS + "'", script)
        self.assertNotIn("__ISOXYA_HIGHLIGHT_CLASS__", script)
        self.assertNotIn(".isy-highlight", script)


if __name__ == "__main__":
    unittest.main()
