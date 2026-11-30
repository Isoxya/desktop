# -*- coding: utf-8 -*-
"""Application release versions use the YY.MM.DD calendar scheme."""

import datetime
import unittest

from isoxya import __version__


class AppVersionTest(unittest.TestCase):
    def test_the_version_is_a_zero_padded_release_date(self):
        self.assertRegex(__version__, r"^\d{2}\.\d{2}\.\d{2}$")
        datetime.datetime.strptime(__version__, "%y.%m.%d")
