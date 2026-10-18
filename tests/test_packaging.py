# -*- coding: utf-8 -*-
"""The installed app is built from a fixed list of packages."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class PackagingTest(unittest.TestCase):
    def test_every_top_level_package_is_installed(self):
        meson = (ROOT / "meson.build").read_text(encoding="utf-8")
        listed = set(re.findall(
            r"'(\w+)'",
            re.search(r"package_dirs = \[(.*?)\]", meson, re.S).group(1)))
        on_disk = {
            path.parent.name
            for path in (ROOT / "webstudio").glob("*/__init__.py")}
        self.assertEqual(
            on_disk - listed, set(),
            "add these packages to package_dirs in meson.build")


if __name__ == "__main__":
    unittest.main()
