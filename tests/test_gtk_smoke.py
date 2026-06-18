# -*- coding: utf-8 -*-
"""GTK smoke test, run only where a working GTK/WebKit stack exists.

Set ``WEBSTUDIO_GTK_TESTS=1`` in the Flatpak SDK (or on a desktop session) to
turn the skip into a real launch-import check.
"""

import os
import subprocess
import sys
import unittest

from tests.support import REPO_ROOT


@unittest.skipUnless(
    os.environ.get("WEBSTUDIO_GTK_TESTS") == "1",
    "set WEBSTUDIO_GTK_TESTS=1 where GTK 4 and libadwaita are installed",
)
class GtkSmokeTest(unittest.TestCase):
    def test_the_application_module_imports(self):
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(REPO_ROOT)
        result = subprocess.run(
            [sys.executable, "-c", "import webstudio.main"],
            cwd=REPO_ROOT, env=environment, capture_output=True, text=True,
            timeout=120,
        )
        self.assertEqual(result.returncode, 0,
                         result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
