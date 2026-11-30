# -*- coding: utf-8 -*-
"""The short run-end sound is optional and never breaks a run."""

import contextlib
import io
import unittest

from isoxya.ui.run.sound import play_notification_sound


class FakeDisplay:
    def __init__(self):
        self.beeps = 0

    def beep(self):
        self.beeps += 1


class SoundTest(unittest.TestCase):
    def test_a_display_gets_one_beep(self):
        display = FakeDisplay()
        self.assertTrue(play_notification_sound(display))
        self.assertEqual(display.beeps, 1)

    def test_no_display_is_not_an_error(self):
        self.assertFalse(play_notification_sound(None))

    def test_a_failing_backend_is_not_an_error(self):
        class Broken:
            def beep(self):
                raise RuntimeError("no sound server")

        with contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(play_notification_sound(Broken()))


if __name__ == "__main__":
    unittest.main()
